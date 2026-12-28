"""
Hedef tespiti + kilitlenme + gimbal komutu — ``main.py`` ve ``gui_main.py`` için ORTAK yol.

* ``detect_best_target``: YOLO sonucundan hedef sınıfındaki en güvenilir kutuyu seçer.
* ``TargetTracker``: her karede kutuyu alır; ``LockOnFsm`` ile kilitlenme durumunu, P kontrolcü
  ile yaw/pitch komutunu üretir.

Bu modül Qt ve ultralytics'e bağımlı değildir; model nesnesi duck-typing ile kullanılır, böylece
birim testlerde sahte model verilebilir.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import config
from control_mapper import ProportionalController, compute_normalized_error
from main_logic import LockFsmConfig, LockOnFsm, LockState, OnLockAcquired, OnLockLost


@dataclass(frozen=True)
class Detection:
    """Piksel cinsinden hedef kutusu (x2/y2 dahil değil) ve güven skoru."""

    x1: int
    y1: int
    x2: int
    y2: int
    conf: float

    @property
    def width(self) -> int:
        return max(0, self.x2 - self.x1)

    @property
    def height(self) -> int:
        return max(0, self.y2 - self.y1)

    @property
    def center(self) -> tuple[float, float]:
        return (self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0


@dataclass(frozen=True)
class TrackResult:
    display_state: LockState  # HUD için (LOST tek karelik döner)
    fsm_state: LockState  # FSM'in kalıcı iç durumu
    detection: Detection | None
    ex: float
    ey: float
    target_ratio: float
    yaw_cmd: int
    pitch_cmd: int

    @property
    def track_ok(self) -> bool:
        return self.detection is not None

    @property
    def locking(self) -> bool:
        """Yarışma telemetrisindeki ``iha_kilitlenme`` alanı için."""
        return self.track_ok and self.fsm_state in (LockState.LOCKING, LockState.LOCKED)

    def competition_box(self) -> tuple[int, int, int, int]:
        """(merkez_x, merkez_y, genişlik, yükseklik) — kilit yoksa sıfırlar."""
        d = self.detection
        if not self.locking or d is None:
            return 0, 0, 0, 0
        cx, cy = d.center
        return int(cx), int(cy), d.width, d.height


def detect_best_target(
    model: Any,
    frame: Any,
    *,
    class_id: int | None,
    class_label: str | None,
    min_conf: float,
) -> Detection | None:
    """
    ``model(frame)`` sonucundaki kutulardan hedef sınıfına uyan en yüksek güvenli olanı döner.

    ``class_id`` / ``class_label`` None ise o filtre uygulanmaz. İkisi birlikte verilirse
    özel ağırlıklarda sınıf kaymasına karşı ikisi de eşleşmelidir.
    """
    frame_h, frame_w = frame.shape[:2]
    results = model(frame, conf=min_conf, verbose=False)
    if not results:
        return None
    result = results[0]
    names = getattr(result, "names", None) or {}
    boxes = getattr(result, "boxes", None)
    if boxes is None or boxes.conf is None or boxes.xyxy is None:
        return None

    best: Detection | None = None
    for i in range(len(boxes)):
        conf = float(boxes.conf[i].item())
        if conf < min_conf:
            continue
        if boxes.cls is not None and (class_id is not None or class_label is not None):
            cls_id = int(boxes.cls[i].item())
            if class_id is not None and cls_id != class_id:
                continue
            if class_label is not None and names.get(cls_id) != class_label:
                continue
        x1, y1, x2, y2 = (float(v) for v in boxes.xyxy[i].tolist())
        x1i = max(0, min(int(round(x1)), frame_w - 1))
        y1i = max(0, min(int(round(y1)), frame_h - 1))
        x2i = max(0, min(int(round(x2)), frame_w - 1))
        y2i = max(0, min(int(round(y2)), frame_h - 1))
        if x2i <= x1i or y2i <= y1i:
            continue
        if best is None or conf > best.conf:
            best = Detection(x1i, y1i, x2i, y2i, conf)
    return best


class TargetTracker:
    """Kilitlenme FSM'i ve P kontrolcüyü tek bir adımda birleştirir."""

    def __init__(
        self,
        fsm_cfg: LockFsmConfig | None = None,
        controller: ProportionalController | None = None,
        *,
        on_lock_acquired: OnLockAcquired | None = None,
        on_lock_lost: OnLockLost | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.controller = controller or ProportionalController()
        self.fsm = LockOnFsm(
            fsm_cfg or LockFsmConfig(),
            logger or logging.getLogger("TargetTracker"),
            on_lock_acquired or (lambda: None),
            on_lock_lost or (lambda _start, _end: None),
        )

    def reset(self) -> None:
        self.fsm.reset()

    def step(
        self,
        now: float,
        detection: Detection | None,
        frame_w: int,
        frame_h: int,
    ) -> TrackResult:
        frame_area = frame_w * frame_h
        if detection is not None:
            cx, cy = detection.center
            ex, ey = compute_normalized_error(cx, cy, frame_w, frame_h)
            area = detection.width * detection.height
            ratio = area / frame_area if frame_area > 0 else 0.0
        else:
            ex, ey, ratio = 0.0, 0.0, 0.0

        display = self.fsm.step(
            now,
            track_ok=detection is not None,
            target_ratio=ratio,
            ex=ex,
            ey=ey,
        )

        # Hedef göründüğü sürece merkeze çek: yalnızca LOCKING'de çekmek hedefi hiç merkeze
        # getirmez (FSM SEARCH → LOCKING geçişi zaten hedefin merkezde olmasını ister).
        if detection is not None:
            yaw, pitch = self.controller.compute_commands(ex=ex, ey=ey)
        else:
            yaw, pitch = 0, 0

        return TrackResult(
            display_state=display,
            fsm_state=self.fsm.state,
            detection=detection,
            ex=ex,
            ey=ey,
            target_ratio=ratio,
            yaw_cmd=yaw,
            pitch_cmd=pitch,
        )


def fsm_config_from_settings() -> LockFsmConfig:
    """``config`` modülündeki AQUILA_LOCK_* değerlerinden FSM ayarı üretir."""
    return LockFsmConfig(
        lock_required_sec=config.LOCK_REQUIRED_SEC,
        lost_grace_sec=config.LOCK_LOST_GRACE_SEC,
        center_tolerance=config.LOCK_CENTER_TOLERANCE,
        min_target_area_ratio=config.LOCK_MIN_TARGET_AREA_RATIO,
    )


def controller_from_settings() -> ProportionalController:
    return ProportionalController(
        kp_yaw=config.TRACK_KP, kp_pitch=config.TRACK_KP, max_cmd=config.GIMBAL_CMD_MAX
    )


def load_yolo_model(path: str) -> Any:
    """ultralytics'i ihtiyaç anında yükler; kurulu değilse ImportError fırlatır."""
    from ultralytics import YOLO

    return YOLO(path)


def detect_with_settings(model: Any, frame: Any) -> Detection | None:
    return detect_best_target(
        model,
        frame,
        class_id=config.TARGET_CLASS_ID,
        class_label=config.TARGET_CLASS_LABEL,
        min_conf=config.YOLO_CONFIDENCE,
    )
