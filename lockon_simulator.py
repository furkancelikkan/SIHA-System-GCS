import random
import time
from enum import Enum, auto

import cv2


class LockState(Enum):
    SEARCH = auto()  # ARAMA
    LOCKING = auto()  # KILITLENIYOR
    LOCKED = auto()  # BASARILI (anlik event)


class DummyTarget:
    """
    Mouse ile suruklenebilen ve otomatik buyuyup kuculebilen sahte hedef.
    - Sol tik + surukle: hedef merkezini tasir
    - Fare tekerlek: boyutu buyutur/kucultur
    - 'r': rastgele boyut/mod
    """

    def __init__(self, frame_w: int, frame_h: int) -> None:
        self.frame_w = frame_w
        self.frame_h = frame_h
        self.cx = frame_w // 2
        self.cy = frame_h // 2
        self.w = max(60, frame_w // 8)
        self.h = max(60, frame_h // 8)
        self.dragging = False
        self.auto_pulse = True
        self._pulse_phase = 0.0

    def on_mouse(self, event, x, y, flags, userdata) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            self.dragging = True
            self.cx, self.cy = x, y
        elif event == cv2.EVENT_MOUSEMOVE and self.dragging:
            self.cx, self.cy = x, y
        elif event == cv2.EVENT_LBUTTONUP:
            self.dragging = False
        elif event == cv2.EVENT_MOUSEWHEEL:
            delta = 1.1 if flags > 0 else 0.9
            self.w = int(self.w * delta)
            self.h = int(self.h * delta)
            self._clamp_size()

    def randomize(self) -> None:
        self.w = random.randint(40, max(60, self.frame_w // 2))
        self.h = random.randint(40, max(60, self.frame_h // 2))
        self.cx = random.randint(self.w // 2, self.frame_w - self.w // 2)
        self.cy = random.randint(self.h // 2, self.frame_h - self.h // 2)
        self.auto_pulse = not self.auto_pulse

    def update(self, dt: float) -> None:
        if self.auto_pulse:
            self._pulse_phase += dt * 2.0
            scale = 1.0 + 0.35 * (1.0 + __import__("math").sin(self._pulse_phase))
            base_w = max(50, self.frame_w // 8)
            base_h = max(50, self.frame_h // 8)
            self.w = int(base_w * scale)
            self.h = int(base_h * scale)
            self._clamp_size()
        self._clamp_pos()

    def rect(self):
        x1 = max(0, self.cx - self.w // 2)
        y1 = max(0, self.cy - self.h // 2)
        x2 = min(self.frame_w - 1, self.cx + self.w // 2)
        y2 = min(self.frame_h - 1, self.cy + self.h // 2)
        return x1, y1, x2, y2

    def area(self) -> int:
        x1, y1, x2, y2 = self.rect()
        return max(0, x2 - x1) * max(0, y2 - y1)

    def _clamp_pos(self) -> None:
        half_w = self.w // 2
        half_h = self.h // 2
        self.cx = max(half_w, min(self.frame_w - half_w, self.cx))
        self.cy = max(half_h, min(self.frame_h - half_h, self.cy))

    def _clamp_size(self) -> None:
        self.w = max(20, min(self.frame_w - 2, self.w))
        self.h = max(20, min(self.frame_h - 2, self.h))


def main() -> None:
    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cap.isOpened():
        raise RuntimeError("Kamera acilamadi. camera_index degerini kontrol et.")

    ok, frame = cap.read()
    if not ok:
        raise RuntimeError("Kameradan ilk kare okunamadi.")

    frame_h, frame_w = frame.shape[:2]
    frame_area = frame_w * frame_h
    min_valid_ratio = 0.05  # %5 alan kurali

    lock_required_sec = 4.0
    grace_sec = 0.2

    target = DummyTarget(frame_w=frame_w, frame_h=frame_h)

    window_name = "Lock-On Simulator"
    cv2.namedWindow(window_name)
    cv2.setMouseCallback(window_name, target.on_mouse)

    state = LockState.SEARCH
    lock_start_time = None
    grace_start_time = None
    lock_accumulated_loss = 0.0
    last_tick = time.time()

    print("[INFO] Simulator basladi.")
    print("[INFO] Q: cikis | R: rastgele mod/boyut | P: auto pulse ac/kapat")

    while True:
        ok, frame = cap.read()
        if not ok:
            continue

        now = time.time()
        dt = max(0.0, now - last_tick)
        last_tick = now

        target.update(dt)
        x1, y1, x2, y2 = target.rect()
        target_area = target.area()
        target_ratio = (target_area / frame_area) if frame_area > 0 else 0.0
        target_valid = target_ratio >= min_valid_ratio

        # ----- STATE MACHINE -----
        if state == LockState.SEARCH:
            if target_valid:
                state = LockState.LOCKING
                lock_start_time = now
                grace_start_time = None
                lock_accumulated_loss = 0.0

        elif state == LockState.LOCKING:
            if target_valid:
                if grace_start_time is not None:
                    lock_accumulated_loss += now - grace_start_time
                    grace_start_time = None

                effective_elapsed = (now - lock_start_time) - lock_accumulated_loss
                if effective_elapsed >= lock_required_sec:
                    state = LockState.LOCKED
            else:
                if grace_start_time is None:
                    grace_start_time = now
                elif (now - grace_start_time) > grace_sec:
                    # 200 ms tolerans asildi -> fail/reset
                    state = LockState.SEARCH
                    lock_start_time = None
                    grace_start_time = None
                    lock_accumulated_loss = 0.0

        elif state == LockState.LOCKED:
            print("KILITLENME BASARILI - SUNUCUYA PAKET GONDERILIYOR")
            # Bu simulator guvenli tasarim geregi dis sisteme paket atmaz.
            # Sadece event logu uretir ve donguyu sifirlar.
            state = LockState.SEARCH
            lock_start_time = None
            grace_start_time = None
            lock_accumulated_loss = 0.0

        # ----- DRAW/UI -----
        if state == LockState.SEARCH:
            color = (255, 0, 0)  # Mavi
            state_text = "DURUM: ARAMA"
            elapsed_text = "Kilitlenme Sayaci: 0.00 s"
        else:
            color = (0, 0, 255)  # Kirmizi
            if lock_start_time is not None:
                effective_elapsed = max(0.0, (now - lock_start_time) - lock_accumulated_loss)
            else:
                effective_elapsed = 0.0
            state_text = "DURUM: KILITLENIYOR"
            elapsed_text = f"Kilitlenme Sayaci: {effective_elapsed:.2f} / {lock_required_sec:.2f} s"

        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

        area_text = f"Hedef Alan Orani: %{target_ratio * 100:.2f} (Esik: %5.00)"
        grace_left = 0.0
        if grace_start_time is not None:
            grace_left = max(0.0, grace_sec - (now - grace_start_time))
        grace_text = f"Tolerans Kalan: {grace_left:.3f} s"
        pulse_text = f"Auto Pulse: {'ON' if target.auto_pulse else 'OFF'}"

        cv2.putText(frame, state_text, (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.putText(frame, area_text, (20, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
        cv2.putText(
            frame, elapsed_text, (20, 105), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2
        )
        cv2.putText(
            frame, grace_text, (20, 140), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2
        )
        cv2.putText(
            frame, pulse_text, (20, 175), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2
        )

        cv2.imshow(window_name, frame)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == ord("r"):
            target.randomize()
        if key == ord("p"):
            target.auto_pulse = not target.auto_pulse

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
