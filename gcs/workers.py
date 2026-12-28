"""
Arka plan iş parçacıkları: video + hedef takibi (VideoThread) ve Unity telemetrisi (TelemetryThread).

VideoThread, ``main.py`` ile AYNI takip yolunu kullanır (``target_tracking``): YOLO tespiti →
``LockOnFsm`` kilitlenme → P kontrolcü komutu. Arayüz yalnızca sonucu (``TrackResult``) alır.
"""

from __future__ import annotations

import json
import logging
import socket
import time

import cv2
import numpy as np
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QImage

import config
from gcs.osd import draw_fpv_osd, draw_target_hud
from target_tracking import (
    TargetTracker,
    controller_from_settings,
    detect_with_settings,
    fsm_config_from_settings,
    load_yolo_model,
)

_log = logging.getLogger("AquilaGCS")


class VideoThread(QThread):
    change_pixmap_signal = Signal(QImage)  # Ekrana görüntü basma sinyali
    log_signal = Signal(str)  # Arayüz log paneline mesaj
    track_signal = Signal(object)  # TrackResult — her kare
    qr_data_signal = Signal(str)  # QR verisi değiştiğinde
    lock_completed_signal = Signal(float, float)  # kilit başlangıç / bitiş (time.time)

    def __init__(self):
        super().__init__()
        self.ai_enabled = False
        self.telemetry_data: dict = {}
        self.qr_detector = cv2.QRCodeDetector()
        self.last_qr_data = ""
        self.tracker = TargetTracker(
            fsm_config_from_settings(),
            controller_from_settings(),
            on_lock_acquired=lambda: self.log_signal.emit(
                "[KİLİT] Kilitlenme başarılı — kilit bitince sunucuya bildirilecek."
            ),
            on_lock_lost=lambda start, end: self.lock_completed_signal.emit(start, end),
            logger=_log,
        )

    def _load_model(self):
        try:
            model = load_yolo_model(config.YOLO_MODEL_PATH)
        except Exception as exc:  # ImportError dahil: video yine de çalışsın
            self.log_signal.emit(
                f"[HATA] YOLO modeli yüklenemedi ({exc}). Video devam ediyor, AI tespiti kapalı."
            )
            return None
        self.log_signal.emit(f"[SİSTEM] YOLO modeli yüklendi: {config.YOLO_MODEL_PATH}")
        return model

    def _receive_frame(self, sock, last_frame_time):
        frame = None
        try:
            data, _addr = sock.recvfrom(config.VIDEO_RECV_MAX_BYTES)
            if data:
                frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is not None:
                    last_frame_time = time.monotonic()
        except TimeoutError:
            pass
        if frame is None:
            w, h = config.VIDEO_DISPLAY_WIDTH, config.VIDEO_DISPLAY_HEIGHT
            frame = np.zeros((h, w, 3), dtype=np.uint8)
            frame[:] = (16, 13, 11)
            if (time.monotonic() - last_frame_time) > config.VIDEO_FRAME_STALE_SEC:
                label = "No video"
                sub = f"waiting for frames on UDP {config.VIDEO_STREAM_UDP_PORT}"
                for text, scale, color, dy in (
                    (label, 0.9, (200, 196, 190), -6),
                    (sub, 0.45, (128, 120, 112), 26),
                ):
                    (tw, _), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
                    cv2.putText(
                        frame,
                        text,
                        ((w - tw) // 2, h // 2 + dy),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        scale,
                        color,
                        1,
                        cv2.LINE_AA,
                    )
        return frame, last_frame_time

    def _decode_qr(self, frame):
        try:
            qr_data, _points, _straight = self.qr_detector.detectAndDecode(frame)
        except Exception:
            _log.exception("QR decode hatasi; kare atlandi.")
            qr_data = ""
        qr_data = (qr_data or "").strip()
        if qr_data != self.last_qr_data:
            self.last_qr_data = qr_data
            self.qr_data_signal.emit(qr_data)

    def _emit_frame(self, frame):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888)
        self.change_pixmap_signal.emit(
            img.scaled(
                config.VIDEO_DISPLAY_WIDTH,
                config.VIDEO_DISPLAY_HEIGHT,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        )

    def run(self):
        self.log_signal.emit(
            f"[SİSTEM] Video UDP alıcısı başlatılıyor "
            f"({config.UDP_BIND_HOST}:{config.VIDEO_STREAM_UDP_PORT})..."
        )
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((config.UDP_BIND_HOST, config.VIDEO_STREAM_UDP_PORT))
        sock.settimeout(config.VIDEO_SOCKET_TIMEOUT_SEC)

        model = self._load_model()
        self.log_signal.emit("[SİSTEM] Kamera aktif. Hedef tespit döngüsü devrede.")
        last_frame_time = time.monotonic()
        frame_counter = 0
        detection = None

        try:
            while not self.isInterruptionRequested():
                try:
                    frame, last_frame_time = self._receive_frame(sock, last_frame_time)
                except OSError:
                    break

                self._decode_qr(frame)

                if not self.ai_enabled or model is None:
                    detection = None
                elif frame_counter % config.YOLO_FRAME_SKIP == 0:
                    try:
                        detection = detect_with_settings(model, frame)
                    except Exception:
                        _log.exception("YOLO predict hatasi; bu karede AI atlandi.")
                        detection = None
                frame_counter += 1

                h, w = frame.shape[:2]
                track = self.tracker.step(time.time(), detection, w, h)
                self.track_signal.emit(track)

                try:
                    draw_target_hud(frame, track, self.telemetry_data)
                    if (time.monotonic() - last_frame_time) <= config.VIDEO_FRAME_STALE_SEC:
                        draw_fpv_osd(frame, self.telemetry_data)
                    self._emit_frame(frame)
                except Exception:
                    _log.exception("VideoThread: OSD/Qt donusumu hatasi; dongu surer.")
        finally:
            try:
                sock.close()
            except OSError:
                pass


class TelemetryThread(QThread):
    """Unity telemetrisini (JSON, UDP config.TELEMETRY_UDP_PORT) okur; arayüz donmaz."""

    telemetry_signal = Signal(dict)
    connection_signal = Signal(bool)
    log_signal = Signal(str)

    def __init__(self):
        super().__init__()
        self.is_connected = False
        self.last_packet_ts = 0.0

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((config.UDP_BIND_HOST, config.TELEMETRY_UDP_PORT))
        sock.settimeout(config.TELEMETRY_SOCKET_TIMEOUT_SEC)

        try:
            while not self.isInterruptionRequested():
                try:
                    data, _addr = sock.recvfrom(config.TELEMETRY_RECV_MAX_BYTES)
                    if not data:
                        continue
                    payload = json.loads(data.decode("utf-8"))
                    if not isinstance(payload, dict):
                        continue
                    if not self.is_connected:
                        self.is_connected = True
                        self.connection_signal.emit(True)
                    self.last_packet_ts = time.monotonic()
                    self.telemetry_signal.emit(payload)
                except TimeoutError:
                    if (
                        self.is_connected
                        and (time.monotonic() - self.last_packet_ts)
                        > config.TELEMETRY_LINK_DEAD_SEC
                    ):
                        self.is_connected = False
                        self.connection_signal.emit(False)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                except OSError:
                    break
                except Exception as exc:
                    _log.exception("TelemetryThread: beklenmeyen hata (dongu surer): %s", exc)
                    time.sleep(0.05)
        finally:
            try:
                sock.close()
            except OSError:
                pass
