import os
import signal
import socket
import threading
import time

import cv2
import numpy as np

import config as app_config
from actuator_interface import ActuatorInterface, ControlCommand
from competition_protocol import time_obj_from_ms
from CompetitionManager import CompetitionManager
from config import Config
from logger import setup_logger
from main_logic import LockState, hud_style_for_state, update_shared_lock_telemetry
from mavlink_listener import MavlinkListener
from state import SharedState
from target_tracking import (
    TargetTracker,
    TrackResult,
    controller_from_settings,
    detect_with_settings,
    fsm_config_from_settings,
    load_yolo_model,
)

# ArduPlane modlarından otonom sayılanlar (doküman 7.1 iha_otonom)
AUTONOMOUS_MODES = {"AUTO", "GUIDED", "RTL", "LOITER", "CIRCLE", "TAKEOFF", "QLAND"}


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
    addr = (app_config.UDP_BIND_HOST, app_config.VIDEO_STREAM_UDP_PORT)
    video_sock.bind(addr)
    video_sock.settimeout(0.05)
    logger.info("UDP JPEG listener bound on %s:%d (timeout=0.05s, recvfrom max 65536)", *addr)
    return video_sock


def make_competition_manager(logger) -> CompetitionManager | None:
    """AQUILA_API_BASE_URL + AQUILA_API_USER/PASS tanımlıysa yarışma sunucusu oturumunu başlatır."""
    base_url = os.getenv("AQUILA_API_BASE_URL", "").strip()
    user, password = app_config.competition_credentials()
    if not (base_url and user and password):
        logger.warning(
            "Yarışma sunucusu kapalı: AQUILA_API_BASE_URL / AQUILA_API_USER / AQUILA_API_PASS yok."
        )
        return None
    cm = CompetitionManager(
        base_url=base_url,
        log=logger.info,
        takim_numarasi=app_config.COMPETITION_TEAM_NUMBER,
    )
    cm.start_session(user, password)
    return cm


def push_vehicle_state(cm: CompetitionManager, telemetry: dict, track: TrackResult | None) -> None:
    """SharedState + son takip sonucu → yarışma telemetrisi (hedef X/Y kutu MERKEZİDİR)."""
    mode = str(telemetry.get("mode") or "").split(" ")[0].upper()
    gps_ms = telemetry.get("gps_time_unix_ms")
    locking = track is not None and track.locking
    cx, cy, bw, bh = track.competition_box() if track is not None else (0, 0, 0, 0)
    cm.update_telemetry_snapshot(
        enlem=telemetry.get("lat"),
        boylam=telemetry.get("lon"),
        irtifa=telemetry.get("alt_m"),
        dikilme=telemetry.get("pitch_deg") or 0.0,
        yonelme=telemetry.get("heading_deg") or 0.0,
        yatis=telemetry.get("roll_deg") or 0.0,
        hiz=telemetry.get("groundspeed_mps") or 0.0,
        batarya=telemetry.get("battery_pct"),
        otonom=1 if mode in AUTONOMOUS_MODES else 0,
        kilitlenme=1 if locking else 0,
        hedef_merkez_x=cx,
        hedef_merkez_y=cy,
        hedef_genislik=bw,
        hedef_yukseklik=bh,
        gps_saati=time_obj_from_ms(gps_ms, include_day=False) if gps_ms else None,
    )


def draw_debug_overlay(frame, track: TrackResult, fps: float) -> None:
    """Hedef kutusu + FSM durumu + hata/komut değerleri (debug penceresi)."""
    frame_h = frame.shape[0]
    d = track.detection
    if d is not None:
        color, thickness, _banner = hud_style_for_state(track.display_state)
        cv2.rectangle(frame, (d.x1, d.y1), (d.x2, d.y2), color, thickness)
        label = "ENEMY_UAV"
        font = cv2.FONT_HERSHEY_SIMPLEX
        (lw, lh), bl = cv2.getTextSize(label, font, 0.65, 2)
        pad = 6
        band_h = lh + bl + 2 * pad
        if d.y1 >= band_h:
            lab_y1, lab_y2, text_y = d.y1 - band_h, d.y1, d.y1 - pad
        else:
            lab_y1 = d.y1 + 2
            lab_y2 = min(frame_h - 1, lab_y1 + band_h)
            text_y = lab_y1 + lh + pad
        cv2.rectangle(frame, (d.x1, lab_y1), (d.x1 + lw + 2 * pad, lab_y2), color, -1)
        cv2.putText(frame, label, (d.x1 + pad, text_y), font, 0.65, (255, 255, 255), 2, cv2.LINE_AA)

    _c, _t, banner = hud_style_for_state(track.display_state)
    white = (255, 255, 255)
    lines = [
        (f"FPS: {fps:.1f}", (20, 35), 0.8, (0, 255, 0)),
        (f"State: {track.display_state.name} | {banner}", (20, 70), 0.7, white),
        (f"Area ratio: %{track.target_ratio * 100:.2f}", (20, 100), 0.7, white),
        (f"ex={track.ex:.2f}, ey={track.ey:.2f}", (20, 130), 0.7, white),
        (f"yaw={track.yaw_cmd}, pitch={track.pitch_cmd}", (20, 160), 0.7, white),
    ]
    for text, org, scale, color in lines:
        cv2.putText(frame, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2)
    if track.display_state == LockState.LOCKED:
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


def main():
    cfg = Config()
    logger = setup_logger(cfg.log_level)
    shared_state = SharedState()

    stop_event = threading.Event()

    def _handle_shutdown(signum, frame):
        logger.info("Shutdown signal received: %s", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    competition = make_competition_manager(logger)

    mavlink_listener = MavlinkListener(
        shared_state=shared_state,
        stop_event=stop_event,
        connection=cfg.mavlink_listener_connection,
        # Varsayılan: gerçek MAVLink. AQUILA_MAVLINK_SIM=1 → rastgele veri (konum üretmez,
        # bu yüzden sunucuya geçerli telemetri gitmez).
        simulation_mode=os.getenv("AQUILA_MAVLINK_SIM", "0") == "1",
        baud=cfg.mavlink_baud,
        connect_timeout_sec=cfg.mavlink_listener_connect_timeout_sec,
        reconnect_sec=cfg.mavlink_listener_reconnect_sec,
        logger=logger,
    )
    mavlink_listener.start()

    # AQUILA_ACTUATOR_DRY_RUN=1 → komut gönderilmez, sadece log.
    actuator = ActuatorInterface(logger=logger, dry_run=app_config.ACTUATOR_DRY_RUN)

    def _on_lock_acquired() -> None:
        # Doküman 8: paket kilit BİTTİKTEN sonra gönderilir; burada sadece log.
        logger.info("KILITLENME BASARILI - kilit bitince sunucuya bildirilecek.")

    def _on_lock_lost(started_wall: float, ended_wall: float) -> None:
        logger.info(
            "Kilit bitti (%.2f s sürdü) - sunucuya kilitlenme bilgisi gönderiliyor.",
            ended_wall - started_wall,
        )
        if competition is not None:
            # Ayrı thread: video döngüsü HTTP beklemez.
            competition.send_kilitlenme_bilgisi_async(ended_wall * 1000.0, otonom=True)

    tracker = TargetTracker(
        fsm_config_from_settings(),
        controller_from_settings(),
        on_lock_acquired=_on_lock_acquired,
        on_lock_lost=_on_lock_lost,
        logger=logger,
    )

    video_sock = None

    try:
        video_sock = init_camera(cfg, logger)
        model = load_yolo_model(app_config.YOLO_MODEL_PATH)
        frame_counter = 0
        last_detection = None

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

            now = time.time()
            fps = 1.0 / max(1e-6, now - prev_t)
            prev_t = now

            if frame_counter % app_config.YOLO_FRAME_SKIP == 0:
                try:
                    last_detection = detect_with_settings(model, frame)
                except Exception:
                    logger.exception("YOLO hatasi; bu karede hedef yok sayildi.")
                    last_detection = None
            frame_counter += 1

            track = tracker.step(now, last_detection, frame_w, frame_h)
            actuator.send(ControlCommand(yaw_cmd=track.yaw_cmd, pitch_cmd=track.pitch_cmd))

            update_shared_lock_telemetry(shared_state, tracker.fsm)
            shared_state.update_video_metrics(
                fps=fps,
                center_error_px=(abs(track.ex) + abs(track.ey)) * 0.5 * frame_w,
            )

            tel = shared_state.snapshot().get("telemetry") or {}
            if competition is not None:
                push_vehicle_state(competition, tel, track)

            draw_telemetry_hud(frame, tel)
            draw_debug_overlay(frame, track, fps)
            cv2.imshow(window_name, frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                stop_event.set()

    finally:
        stop_event.set()
        mavlink_listener.join(timeout=5.0)
        actuator.close()
        if competition is not None:
            competition.shutdown()

        if video_sock is not None:
            try:
                video_sock.close()
            except OSError:
                pass
        cv2.destroyAllWindows()
        logger.info("System shutdown complete.")


if __name__ == "__main__":
    main()
