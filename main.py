import queue
import signal
import socket
import threading
import time

import cv2
import numpy as np
from ultralytics import YOLO

from actuator_interface import ActuatorInterface, ControlCommand
from config import Config
from control_mapper import ProportionalController, compute_normalized_error
from logger import setup_logger
from main_logic import (
    LockFsmConfig,
    LockOnFsm,
    LockState,
    hud_style_for_state,
    update_shared_lock_telemetry,
)
from mavlink_listener import MavlinkListener
from state import SharedState
from telemetry_worker import (
    TelemetryUploader,
    post_lock_ended_packet,
    post_lock_success_packet,
)


def draw_telemetry_hud(frame, telemetry: dict) -> None:
    """Sağ üst köşede Mod / İrtifa / Hız (HERSHEY fontu bazı Türkçe gliflerde kısıtlı olabilir)."""
    w = frame.shape[1]
    mode = telemetry.get("mode")
    alt_m = telemetry.get("alt_m")
    airspeed = telemetry.get("airspeed_mps")
    mode_s = str(mode) if mode is not None else "—"
    alt_s = f"{alt_m:.1f}" if alt_m is not None else "—"
    spd_s = f"{airspeed:.1f}" if airspeed is not None else "—"
    lines = (
        f"Mod: {mode_s}",
        f"İrtifa: {alt_s} m",
        f"Hız: {spd_s} m/s",
    )
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.65
    thickness = 2
    color = (0, 255, 255)
    margin_x = 16
    line_gap = 8
    y_baseline = 30
    for line in lines:
        (tw, th), bl = cv2.getTextSize(line, font, scale, thickness)
        x = max(margin_x, w - tw - margin_x)
        cv2.putText(
            frame,
            line,
            (x, y_baseline),
            font,
            scale,
            color,
            thickness,
            cv2.LINE_AA,
        )
        y_baseline += th + bl + line_gap


def make_no_signal_frame() -> np.ndarray:
    """Unity JPEG gelmediğinde döngüyü besleyen siyah placeholder (HUD / state machine devam eder)."""
    h, w = 480, 640
    frame = np.zeros((h, w, 3), dtype=np.uint8)
    text = "NO SIGNAL - WAITING FOR UNITY..."
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.65
    thickness = 3
    color_bgr = (0, 0, 255)
    (tw, th), bl = cv2.getTextSize(text, font, scale, thickness)
    x = max(0, (w - tw) // 2)
    y = max(th, (h + th) // 2)
    cv2.putText(frame, text, (x, y), font, scale, color_bgr, thickness, cv2.LINE_AA)
    return frame


def init_camera(cfg: Config, logger):
    """Unity'den gelen raw JPEG UDP paketlerini dinlemek için soket (VideoCapture yok)."""
    video_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    video_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    video_sock.bind(("127.0.0.1", 5000))
    video_sock.settimeout(0.05)
    logger.info("UDP JPEG listener bound on 127.0.0.1:5000 (timeout=0.05s, recvfrom max 65536)")
    return video_sock


def push_latest_snapshot_nonblocking(q: "queue.Queue[dict]", snapshot: dict):
    try:
        q.put_nowait(snapshot)
    except queue.Full:
        try:
            q.get_nowait()  # eski snapshot'u at
        except queue.Empty:
            pass
        try:
            q.put_nowait(snapshot)
        except queue.Full:
            pass


def main():
    cfg = Config()
    logger = setup_logger(cfg.log_level)
    shared_state = SharedState()

    stop_event = threading.Event()
    state_queue: queue.Queue[dict] = queue.Queue(maxsize=1)

    def _handle_shutdown(signum, frame):
        logger.info("Shutdown signal received: %s", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    uploader = TelemetryUploader(
        state_queue=state_queue,
        stop_event=stop_event,
        api_url=cfg.api_url,
        api_token=cfg.api_token,
        period_sec=cfg.api_period_sec,
        timeout_sec=cfg.api_timeout_sec,
        logger=logger,
        uav_id=cfg.uav_id,
    )
    uploader.start()

    mavlink_listener = MavlinkListener(
        shared_state=shared_state,
        stop_event=stop_event,
        connection=cfg.mavlink_listener_connection,
        simulation_mode=True,
        baud=cfg.mavlink_baud,
        connect_timeout_sec=cfg.mavlink_listener_connect_timeout_sec,
        reconnect_sec=cfg.mavlink_listener_reconnect_sec,
        logger=logger,
    )
    mavlink_listener.start()

    actuator = ActuatorInterface(logger=logger, dry_run=True)
    controller = ProportionalController(kp_yaw=80.0, kp_pitch=80.0, max_cmd=100)

    video_sock = None

    try:
        video_sock = init_camera(cfg, logger)
        # Placeholder ile aynı boyut; gerçek JPEG gelince güncellenir.
        frame_w, frame_h = 640, 480
        frame_area = frame_w * frame_h

        min_valid_ratio = 0.05
        fsm_cfg = LockFsmConfig(
            lock_required_sec=4.0,
            lost_grace_sec=0.2,
            center_tolerance=0.15,
            min_target_area_ratio=min_valid_ratio,
        )

        def _on_lock_acquired() -> None:
            logger.info("KILITLENME BASARILI - SUNUCUYA PAKET GONDERILIYOR")
            try:
                lock_snapshot = shared_state.snapshot()
                status_code = post_lock_success_packet(
                    state_snapshot=lock_snapshot,
                    box_x=box_x,
                    box_y=box_y,
                    box_w=box_w,
                    box_h=box_h,
                    timeout_sec=cfg.api_timeout_sec,
                )
                if status_code != 200:
                    logger.warning("Lock API POST failed with HTTP %s", status_code)
            except Exception as exc:
                logger.warning("Lock API POST exception: %s", exc)

        def _on_lock_lost(started_wall: float, ended_wall: float) -> None:
            logger.info("Hedef kaybedildi — kilit bitişi sunucuya iletiliyor.")
            try:
                end_snap = shared_state.snapshot()
                status_code = post_lock_ended_packet(
                    end_snap,
                    lock_started_wall=started_wall,
                    lock_ended_wall=ended_wall,
                    timeout_sec=cfg.api_timeout_sec,
                )
                if status_code != 200:
                    logger.warning("Lock end API POST failed with HTTP %s", status_code)
            except Exception as exc:
                logger.warning("Lock end API exception: %s", exc)

        fsm = LockOnFsm(fsm_cfg, logger, _on_lock_acquired, _on_lock_lost)

        box_x, box_y, box_w, box_h = 0, 0, 0, 0
        model = YOLO("yolo11n.pt")
        # COCO: class 4 = airplane (kitap simülasyonu: tek hedef sınıfı).
        coco_airplane_class_id = 4
        frame_skip = 3
        frame_counter = 0

        window_name = "Aquila Camera Feed (Debug)"
        cv2.namedWindow(window_name)

        prev_t = time.time()
        while not stop_event.is_set():
            frame = None
            try:
                data, _addr = video_sock.recvfrom(65536)
                if data:
                    frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
            except TimeoutError:
                pass
            except OSError:
                if stop_event.is_set():
                    break

            if frame is None:
                frame = make_no_signal_frame()
                frame_h, frame_w = frame.shape[:2]
            else:
                frame_h, frame_w = frame.shape[:2]
            frame_area = frame_w * frame_h

            now = time.time()
            dt = max(1e-6, now - prev_t)
            prev_t = now
            fps = 1.0 / dt

            run_inference = (frame_counter % frame_skip) == 0
            frame_counter += 1
            if run_inference:
                detected = False
                try:
                    yolo_results = model(frame, verbose=False)
                    if yolo_results:
                        result = yolo_results[0]
                        names = result.names or {}
                        boxes = result.boxes
                        if boxes is not None and boxes.conf is not None and boxes.cls is not None:
                            best_conf = -1.0
                            best_coords = None
                            for i in range(len(boxes)):
                                cls_id = int(boxes.cls[i].item())
                                # COCO id + etiket: özel ağırlıklarda sınıf kaymasına karşı çift doğrulama.
                                cls_label = names.get(cls_id)
                                if cls_id != coco_airplane_class_id or cls_label != "airplane":
                                    continue
                                conf = float(boxes.conf[i].item())
                                if conf > best_conf:
                                    xyxy = boxes.xyxy[i].tolist()
                                    best_conf = conf
                                    best_coords = xyxy
                            if best_coords is not None:
                                x1_det, y1_det, x2_det, y2_det = best_coords
                                x1_det = max(0, min(int(round(x1_det)), frame_w - 1))
                                y1_det = max(0, min(int(round(y1_det)), frame_h - 1))
                                x2_det = max(0, min(int(round(x2_det)), frame_w - 1))
                                y2_det = max(0, min(int(round(y2_det)), frame_h - 1))
                                if x2_det > x1_det and y2_det > y1_det:
                                    box_x = x1_det
                                    box_y = y1_det
                                    box_w = x2_det - x1_det
                                    box_h = y2_det - y1_det
                                    detected = True
                except Exception:
                    logger.exception(
                        "YOLO / hedef kutusu isleme hatasi; bu karede hedef yok sayildi."
                    )
                # Inference karesinde hedef bulunamazsa hedefi kayip say;
                # state machine bu karede tolerans surecini dogal olarak baslatir.
                if not detected:
                    box_w, box_h = 0, 0

            track_ok = box_w > 0 and box_h > 0

            if track_ok and box_w > 0 and box_h > 0:
                x1 = max(0, box_x)
                y1 = max(0, box_y)
                x2 = min(frame_w - 1, box_x + box_w)
                y2 = min(frame_h - 1, box_y + box_h)
            else:
                x1, y1, x2, y2 = 0, 0, 0, 0

            target_area = max(0, x2 - x1) * max(0, y2 - y1)
            target_ratio = (target_area / frame_area) if frame_area > 0 else 0.0
            ex, ey = compute_normalized_error(
                target_cx=(x1 + x2) / 2.0,
                target_cy=(y1 + y2) / 2.0,
                frame_w=frame_w,
                frame_h=frame_h,
            )

            now_wall = time.time()
            display_state = fsm.step(
                now_wall,
                track_ok=track_ok,
                target_ratio=target_ratio,
                ex=ex,
                ey=ey,
            )

            if (
                display_state in (LockState.SEARCH, LockState.LOST)
                or fsm.state == LockState.SEARCH
                or not track_ok
            ):
                cmd = ControlCommand(yaw_cmd=0, pitch_cmd=0)
            else:
                yaw_cmd, pitch_cmd = controller.compute_commands(ex=ex, ey=ey)
                cmd = ControlCommand(yaw_cmd=yaw_cmd, pitch_cmd=pitch_cmd)
            actuator.send(cmd)

            update_shared_lock_telemetry(shared_state, fsm)
            shared_state.update_video_metrics(
                fps=fps,
                center_error_px=(abs(ex) + abs(ey)) * 0.5 * frame_w,
            )

            snapshot = shared_state.snapshot()
            push_latest_snapshot_nonblocking(state_queue, snapshot)

            tel = snapshot.get("telemetry") or {}
            draw_telemetry_hud(frame, tel)

            if track_ok:
                box_color_bgr, box_thickness, _banner = hud_style_for_state(display_state)
                cv2.rectangle(frame, (x1, y1), (x2, y2), box_color_bgr, box_thickness)
                label = "ENEMY_UAV"
                lbl_font = cv2.FONT_HERSHEY_SIMPLEX
                lbl_scale = 0.65
                lbl_thick = 2
                (lw, lh), bl = cv2.getTextSize(label, lbl_font, lbl_scale, lbl_thick)
                pad = 6
                band_h = lh + bl + 2 * pad
                if y1 >= band_h:
                    lab_y2 = y1
                    lab_y1 = y1 - band_h
                    text_y = lab_y2 - pad
                else:
                    lab_y1 = y1 + 2
                    lab_y2 = min(frame_h - 1, lab_y1 + band_h)
                    text_y = lab_y1 + lh + pad
                cv2.rectangle(
                    frame,
                    (x1, lab_y1),
                    (x1 + lw + 2 * pad, lab_y2),
                    box_color_bgr,
                    -1,
                )
                cv2.putText(
                    frame,
                    label,
                    (x1 + pad, text_y),
                    lbl_font,
                    lbl_scale,
                    (255, 255, 255),
                    lbl_thick,
                    cv2.LINE_AA,
                )

            cv2.putText(
                frame, f"FPS: {fps:.1f}", (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2
            )
            _bc, _bt, state_banner = hud_style_for_state(display_state)
            cv2.putText(
                frame,
                f"State: {display_state.name} | {state_banner}",
                (20, 70),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (255, 255, 255),
                2,
            )
            if display_state == LockState.LOCKED:
                cv2.putText(
                    frame,
                    "LOCK ACTIVE",
                    (20, 230),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.0,
                    (0, 0, 255),
                    3,
                    cv2.LINE_AA,
                )
            cv2.putText(
                frame,
                f"Area ratio: %{target_ratio * 100:.2f}",
                (20, 100),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (255, 255, 255),
                2,
            )
            cv2.putText(
                frame,
                f"ex={ex:.2f}, ey={ey:.2f}",
                (20, 130),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (255, 255, 255),
                2,
            )
            cv2.putText(
                frame,
                f"yaw={cmd.yaw_cmd}, pitch={cmd.pitch_cmd}",
                (20, 160),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (255, 255, 255),
                2,
            )
            cv2.putText(
                frame,
                "YOLO target: airplane (COCO class 4) -> track as ENEMY_UAV",
                (20, 195),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (180, 220, 180),
                2,
            )

            cv2.imshow(window_name, frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                stop_event.set()

    finally:
        stop_event.set()
        mavlink_listener.join(timeout=5.0)
        uploader.join(timeout=3.0)

        if video_sock is not None:
            try:
                video_sock.close()
            except OSError:
                pass
        cv2.destroyAllWindows()
        logger.info("System shutdown complete.")


if __name__ == "__main__":
    main()
