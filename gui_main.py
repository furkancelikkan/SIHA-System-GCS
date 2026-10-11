import json
import logging
import math
import os
import socket
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from pymavlink import mavutil
from PySide6.QtCore import QDateTime, QObject, Qt, QThread, QTime, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDial,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLCDNumber,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from ultralytics import YOLO

try:
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView

    WEBENGINE_AVAILABLE = True
except ImportError:
    QWebEngineView = None
    QWebEngineSettings = None
    WEBENGINE_AVAILABLE = False

import config
from CompetitionManager import CompetitionManager
from hss_corridor_pathfinding import compute_hss_corridor_overlay
from logger import setup_gcs_logging
from mavlink_payloads import command_long_arm_disarm_send, set_position_target_global_int_send


class UiLogEmitter(QObject):
    log_signal = Signal(str, str, str)


class MapBridge(QObject):
    telemetryChanged = Signal(float, float, float, str)
    hssChanged = Signal(str)
    geofenceChanged = Signal(float, float, float, float)
    waypointChanged = Signal(str)
    predictionOverlayChanged = Signal(str)
    dataFlowChanged = Signal(bool)
    logSignal = Signal(str)

    @Slot(str)
    def jsLog(self, message):
        msg = str(message)
        logging.getLogger("AquilaGCS").info("[Leaflet] %s", msg)
        self.logSignal.emit(msg)


class QtLogHandler(logging.Handler):
    def __init__(self, emitter):
        super().__init__()
        self.emitter = emitter

    def emit(self, record):
        try:
            ts = time.strftime("%H:%M:%S", time.localtime(record.created))
            level = record.levelname.upper()
            module = record.name
            msg = record.getMessage()
            line = f"[{ts} | {level}] {module} | {msg}"
            self.emitter.log_signal.emit(line, level, msg)
        except Exception:
            pass


class StreamToLogger:
    def __init__(self, logger, level):
        self.logger = logger
        self.level = level
        self._buffer = ""

    def write(self, text):
        if not text:
            return
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.strip()
            if line:
                self.logger.log(self.level, line)

    def flush(self):
        if self._buffer.strip():
            self.logger.log(self.level, self._buffer.strip())
        self._buffer = ""


class HssRadarWidget(QWidget):
    """HSS yasaklı bölge noktalarını normalize koordinatlarla çizer."""

    def __init__(self):
        super().__init__()
        self._zones = []
        self._boundary_padding = 16
        self._zoom_scale = 1.0
        self._zoom_min = 0.5
        self._zoom_max = 6.0
        self._zoom_step = 1.15
        self._flight_bounds = None
        self._track_history = []
        self._waypoints = []
        self._aircraft_state = {"lat": None, "lon": None, "heading": 0.0, "mode": ""}
        self.setMinimumHeight(220)

    def set_zones(self, zones):
        self._zones = zones or []
        self.update()

    def set_zoom_scale(self, zoom_scale):
        self._zoom_scale = max(self._zoom_min, min(self._zoom_max, float(zoom_scale)))
        self.update()

    def set_flight_bounds(self, bounds):
        self._flight_bounds = dict(bounds or {})
        self.update()

    def set_track_history(self, history_points):
        self._track_history = list(history_points or [])
        self.update()

    def set_waypoints(self, waypoints):
        self._waypoints = list(waypoints or [])
        self.update()

    def set_aircraft_state(self, lat, lon, heading, mode_text):
        self._aircraft_state = {
            "lat": lat,
            "lon": lon,
            "heading": float(heading or 0.0),
            "mode": str(mode_text or ""),
        }
        self.update()

    def _geo_to_pixel(self, lat, lon, boundary_rect):
        if not self._flight_bounds:
            return None
        b = self._flight_bounds
        try:
            lat = float(lat)
            lon = float(lon)
            min_lat = float(b["min_lat"])
            max_lat = float(b["max_lat"])
            min_lon = float(b["min_lon"])
            max_lon = float(b["max_lon"])
        except (TypeError, ValueError, KeyError):
            return None
        lat_span = max(1e-9, max_lat - min_lat)
        lon_span = max(1e-9, max_lon - min_lon)
        xn = ((lon - min_lon) / lon_span) * 2.0 - 1.0
        yn = ((lat - min_lat) / lat_span) * 2.0 - 1.0
        xn = max(-1.0, min(1.0, xn))
        yn = max(-1.0, min(1.0, yn))
        cx, cy = boundary_rect.center().x(), boundary_rect.center().y()
        half_w = (boundary_rect.width() * 0.5) * self._zoom_scale
        half_h = (boundary_rect.height() * 0.5) * self._zoom_scale
        px = cx + (xn * half_w)
        py = cy - (yn * half_h)
        return px, py

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta > 0:
            self.set_zoom_scale(self._zoom_scale * self._zoom_step)
        elif delta < 0:
            self.set_zoom_scale(self._zoom_scale / self._zoom_step)
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#102030"))

        boundary_rect = self.rect().adjusted(
            self._boundary_padding,
            self._boundary_padding,
            -self._boundary_padding,
            -self._boundary_padding,
        )
        cx, cy = boundary_rect.center().x(), boundary_rect.center().y()
        radius = min(boundary_rect.width(), boundary_rect.height()) * 0.5
        scaled_half_w = (boundary_rect.width() * 0.5) * self._zoom_scale
        scaled_half_h = (boundary_rect.height() * 0.5) * self._zoom_scale
        scaled_radius = radius * self._zoom_scale

        # Görsel yerine taktik katman: grid + geofence + rota + HSS
        grid_pen = QPen(QColor("#2f4564"))
        grid_pen.setWidth(1)
        painter.setPen(grid_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(boundary_rect.center(), int(radius * 0.9), int(radius * 0.9))
        painter.drawEllipse(boundary_rect.center(), int(radius * 0.6), int(radius * 0.6))
        painter.drawEllipse(boundary_rect.center(), int(radius * 0.3), int(radius * 0.3))
        painter.drawLine(int(cx - radius), int(cy), int(cx + radius), int(cy))
        painter.drawLine(int(cx), int(cy - radius), int(cx), int(cy + radius))
        # Daha okunaklı taktik alan için ek grid çizgileri
        for idx in range(1, 4):
            x = boundary_rect.left() + (boundary_rect.width() * idx) / 4.0
            y = boundary_rect.top() + (boundary_rect.height() * idx) / 4.0
            painter.drawLine(int(x), boundary_rect.top(), int(x), boundary_rect.bottom())
            painter.drawLine(boundary_rect.left(), int(y), boundary_rect.right(), int(y))

        painter.save()
        painter.setClipRect(boundary_rect)
        if len(self._track_history) >= 2:
            points = []
            for lat, lon in self._track_history:
                px_py = self._geo_to_pixel(lat, lon, boundary_rect)
                if px_py is not None:
                    points.append(px_py)
            if len(points) >= 2:
                painter.setPen(QPen(QColor("#b5179e"), 3))
                for idx in range(1, len(points)):
                    p1 = points[idx - 1]
                    p2 = points[idx]
                    painter.drawLine(int(p1[0]), int(p1[1]), int(p2[0]), int(p2[1]))
                p_end = points[-1]
                painter.setBrush(QBrush(QColor("#2dd4bf")))
                painter.setPen(QPen(QColor("#2dd4bf"), 1))
                painter.drawEllipse(int(p_end[0] - 4), int(p_end[1] - 4), 8, 8)

        waypoint_pixels = []
        for wp in self._waypoints:
            if not isinstance(wp, dict):
                continue
            px_py = self._geo_to_pixel(wp.get("lat"), wp.get("lon"), boundary_rect)
            if px_py is None:
                continue
            waypoint_pixels.append(px_py)
            wx, wy = px_py
            painter.setPen(QPen(QColor("#ffd166"), 2))
            painter.setBrush(QBrush(QColor(255, 209, 102, 70)))
            painter.drawEllipse(int(wx - 6), int(wy - 6), 12, 12)
            painter.drawText(int(wx + 8), int(wy - 8), "WP")

        if len(waypoint_pixels) >= 2:
            painter.setPen(QPen(QColor("#ffd166"), 2, Qt.DashLine))
            for idx in range(1, len(waypoint_pixels)):
                p1 = waypoint_pixels[idx - 1]
                p2 = waypoint_pixels[idx]
                painter.drawLine(int(p1[0]), int(p1[1]), int(p2[0]), int(p2[1]))

        for zone in self._zones:
            zx = float(zone.get("x", 0.0))
            zy = float(zone.get("y", 0.0))
            zr = float(zone.get("r", 0.04))
            px = cx + (max(-1.0, min(1.0, zx)) * scaled_half_w)
            py = cy - (max(-1.0, min(1.0, zy)) * scaled_half_h)
            pr = max(3.0, min(scaled_radius * 0.5, zr * scaled_radius))
            painter.setPen(QPen(QColor("#ff6b6b"), 1))
            painter.setBrush(QBrush(QColor(255, 0, 0, 80)))
            painter.drawEllipse(int(px - pr), int(py - pr), int(pr * 2), int(pr * 2))

        ac_lat = self._aircraft_state.get("lat")
        ac_lon = self._aircraft_state.get("lon")
        ac_px_py = self._geo_to_pixel(ac_lat, ac_lon, boundary_rect)
        if ac_px_py is not None:
            ax, ay = ac_px_py
            painter.setPen(QPen(QColor("#ff4d4f"), 2))
            painter.drawLine(int(ax - 8), int(ay), int(ax + 8), int(ay))
            painter.drawLine(int(ax), int(ay - 8), int(ax), int(ay + 8))
            if waypoint_pixels:
                twx, twy = waypoint_pixels[-1]
                painter.setPen(QPen(QColor("#90e0ef"), 2))
                painter.drawLine(int(ax), int(ay), int(twx), int(twy))
            mode = self._aircraft_state.get("mode", "")
            if mode:
                painter.setPen(QPen(QColor("#8ecae6"), 1))
                painter.setBrush(QBrush(QColor(20, 40, 70, 180)))
                painter.drawRoundedRect(int(ax + 10), int(ay - 18), 86, 18, 4, 4)
                painter.drawText(int(ax + 14), int(ay - 5), f"{mode}")
        painter.restore()

        painter.setPen(QPen(QColor("#ff4d4f"), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(boundary_rect)

        painter.setPen(QColor("#8ecae6"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
        painter.drawText(10, 20, "HSS RADAR")
        painter.drawText(10, 38, "Flight Area Boundary")
        painter.drawText(10, 56, f"Zoom: x{self._zoom_scale:.2f}")
        painter.drawText(10, self.height() - 10, f"Zones: {len(self._zones)}")
        if self._flight_bounds:
            b = self._flight_bounds
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(
                boundary_rect.left() + 4, boundary_rect.top() - 4, f"LAT {b['max_lat']:.6f}"
            )
            painter.drawText(
                boundary_rect.left() + 4, boundary_rect.bottom() + 14, f"LAT {b['min_lat']:.6f}"
            )
            painter.drawText(
                boundary_rect.left() + 4, boundary_rect.bottom() + 28, f"LON {b['min_lon']:.6f}"
            )
            painter.drawText(
                boundary_rect.right() - 120, boundary_rect.bottom() + 28, f"LON {b['max_lon']:.6f}"
            )


# --- ARKA PLAN İŞÇİSİ (KAMERA VE YOLO BURADA ÇALIŞACAK) ---
class VideoThread(QThread):
    change_pixmap_signal = Signal(QImage)  # Ekrana görüntü basma sinyali
    log_signal = Signal(str)  # Terminale log basma sinyali
    detection_signal = Signal(object)  # Tespit verisini UI'a iletir
    qr_data_signal = Signal(str)  # QR verisini asenkron iletir

    def __init__(self):
        super().__init__()
        self.ai_enabled = False
        self.smoothed_target_center = None
        self.tracking_alpha = 0.25
        self.telemetry_data = {}
        self.qr_detector = cv2.QRCodeDetector()
        self.last_qr_data = ""

    def run(self):
        self.log_signal.emit(
            f"[SİSTEM] Video UDP alıcısı başlatılıyor ({config.UDP_BIND_HOST}:{config.VIDEO_STREAM_UDP_PORT})..."
        )
        video_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        video_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        video_sock.bind((config.UDP_BIND_HOST, config.VIDEO_STREAM_UDP_PORT))
        video_sock.settimeout(config.VIDEO_SOCKET_TIMEOUT_SEC)
        last_frame_time = time.monotonic()

        try:
            model = YOLO("yolo11n.pt")
            self.log_signal.emit("[SİSTEM] YOLOv11 modeli başarıyla yüklendi: yolo11n.pt")
        except Exception as e:
            self.log_signal.emit(f"[HATA] YOLOv11 modeli yüklenemedi: {e}")
            video_sock.close()
            return

        self.log_signal.emit("[SİSTEM] Kamera aktif. Hedef tespit döngüsü devrede.")

        lock_color = (0, 0, 255)

        def draw_fpv_osd(img):
            h, w = img.shape[:2]
            margin_x, margin_y = 40, 40
            osd_font = cv2.FONT_HERSHEY_SIMPLEX
            osd_scale = 0.5
            osd_thickness = 1
            osd_color = (0, 255, 0)
            usable_h = max(1, h - 2 * margin_y)
            line_h = 18

            def clamp_text_x(text, desired_x):
                (tw_local, _), _ = cv2.getTextSize(text, osd_font, osd_scale, osd_thickness)
                return max(margin_x, min(desired_x, w - margin_x - tw_local))

            def clamp_text_y(desired_y):
                return max(margin_y, min(desired_y, h - margin_y))

            top_y = clamp_text_y(margin_y)
            cv2.putText(
                img,
                "SATS: 17",
                (clamp_text_x("SATS: 17", margin_x), top_y),
                osd_font,
                osd_scale,
                osd_color,
                osd_thickness,
                cv2.LINE_AA,
            )
            strip = "| NW | N | NE |"
            (tw, _), _ = cv2.getTextSize(strip, osd_font, osd_scale, osd_thickness)
            cv2.putText(
                img,
                strip,
                (clamp_text_x(strip, (w - tw) // 2), top_y),
                osd_font,
                osd_scale,
                osd_color,
                osd_thickness,
                cv2.LINE_AA,
            )
            hdg_line = "HDG: 61°"
            (tw_hdg, _), _ = cv2.getTextSize(hdg_line, osd_font, osd_scale, osd_thickness)
            cv2.putText(
                img,
                hdg_line,
                (clamp_text_x(hdg_line, (w - tw_hdg) // 2), clamp_text_y(top_y + line_h)),
                osd_font,
                osd_scale,
                osd_color,
                osd_thickness,
                cv2.LINE_AA,
            )
            y_base = clamp_text_y(margin_y + usable_h)
            cv2.putText(
                img,
                "16.5 V",
                (clamp_text_x("16.5 V", margin_x), clamp_text_y(y_base - 2 * line_h)),
                osd_font,
                osd_scale,
                osd_color,
                osd_thickness,
                cv2.LINE_AA,
            )
            cv2.putText(
                img,
                "0.0 A",
                (clamp_text_x("0.0 A", margin_x), clamp_text_y(y_base - line_h)),
                osd_font,
                osd_scale,
                osd_color,
                osd_thickness,
                cv2.LINE_AA,
            )
            cv2.putText(
                img,
                "1200 mAh",
                (clamp_text_x("1200 mAh", margin_x), y_base),
                osd_font,
                osd_scale,
                osd_color,
                osd_thickness,
                cv2.LINE_AA,
            )
            coords = "LAT: 38.7013900   LON: 27.4541222"
            (tw_coords, _), _ = cv2.getTextSize(coords, osd_font, osd_scale, osd_thickness)
            cv2.putText(
                img,
                coords,
                (clamp_text_x(coords, (w - tw_coords) // 2), clamp_text_y(h - margin_y)),
                osd_font,
                osd_scale,
                osd_color,
                osd_thickness,
                cv2.LINE_AA,
            )

        while True:
            frame = None
            try:
                data, _addr = video_sock.recvfrom(config.VIDEO_RECV_MAX_BYTES)
                if data:
                    frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if frame is not None:
                        last_frame_time = time.monotonic()
            except TimeoutError:
                pass
            except OSError:
                break

            if frame is None:
                black_w, black_h = config.VIDEO_DISPLAY_WIDTH, config.VIDEO_DISPLAY_HEIGHT
                frame = np.zeros((black_h, black_w, 3), dtype=np.uint8)
                if (time.monotonic() - last_frame_time) > config.VIDEO_FRAME_STALE_SEC:
                    cv2.putText(
                        frame,
                        f"VIDEO DISCONNECTED (UDP {config.VIDEO_STREAM_UDP_PORT})",
                        (130, 290),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.7,
                        (0, 0, 255),
                        2,
                        cv2.LINE_AA,
                    )

            if frame is not None:
                try:
                    qr_data, _points, _straight_qrcode = self.qr_detector.detectAndDecode(frame)
                except Exception:
                    logging.getLogger("AquilaGCS").exception("QR decode hatasi; kare atlandi.")
                    qr_data = ""
                qr_data = (qr_data or "").strip()
                if qr_data != self.last_qr_data:
                    self.last_qr_data = qr_data
                    self.qr_data_signal.emit(qr_data)

                target_detected = False
                target_center = None

                if self.ai_enabled:
                    try:
                        results = model.predict(frame, conf=config.YOLO_CONFIDENCE, verbose=False)
                    except Exception:
                        logging.getLogger("AquilaGCS").exception(
                            "YOLO predict hatasi; bu karede AI atlandi."
                        )
                        results = []

                    for result in results:
                        boxes = result.boxes
                        if boxes is None:
                            continue

                        for box in boxes:
                            x1, y1, x2, y2 = box.xyxy[0].tolist()
                            x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
                            target_detected = True
                            raw_center = ((x1 + x2) // 2, (y1 + y2) // 2)
                            if self.smoothed_target_center is None:
                                self.smoothed_target_center = raw_center
                            else:
                                sx, sy = self.smoothed_target_center
                                rx, ry = raw_center
                                alpha = self.tracking_alpha
                                self.smoothed_target_center = (
                                    int((1 - alpha) * sx + alpha * rx),
                                    int((1 - alpha) * sy + alpha * ry),
                                )
                            target_center = self.smoothed_target_center
                            cx, cy = target_center
                            h_frame, w_frame = frame.shape[:2]
                            hud_color = lock_color
                            frame_center = (w_frame // 2, h_frame // 2)
                            conf = float(box.conf[0].item() if box.conf is not None else 0.0)
                            conf_percent = max(0, min(100, int(conf * 100)))

                            cv2.rectangle(frame, (x1, y1), (x2, y2), hud_color, 1)
                            cv2.line(frame, frame_center, (cx, cy), hud_color, 1)
                            cv2.line(frame, (cx - 6, cy), (cx + 6, cy), hud_color, 1)
                            cv2.line(frame, (cx, cy - 6), (cx, cy + 6), hud_color, 1)
                            cv2.circle(frame, (cx, cy), 2, hud_color, -1)

                            text_x = min(w_frame - 190, x2 + 8)
                            text_y = max(24, y1 - 10)
                            alt_m = float(self.telemetry_data.get("alt", 0.0))
                            if alt_m > 0:
                                dx = cx - frame_center[0]
                                dy = cy - frame_center[1]
                                offset_ratio = math.hypot(dx, dy) / max(
                                    1.0, math.hypot(frame_center[0], frame_center[1])
                                )
                                horizontal_m = alt_m * offset_ratio * 2.2
                                target_range = int(max(1.0, math.hypot(alt_m, horizontal_m)))
                                range_text = f"RANGE: {target_range}m"
                            else:
                                range_text = "RANGE: ---m"
                            telemetry_lines = [
                                "TGT_LOCK: ACTIVE",
                                range_text,
                                f"CONF: %{conf_percent}",
                            ]
                            for i, line in enumerate(telemetry_lines):
                                cv2.putText(
                                    frame,
                                    line,
                                    (text_x, text_y + i * 16),
                                    cv2.FONT_HERSHEY_SIMPLEX,
                                    0.45,
                                    hud_color,
                                    1,
                                    cv2.LINE_AA,
                                )
                if not target_detected:
                    self.smoothed_target_center = None

                h_frame, w_frame = frame.shape[:2]
                detection_payload = {
                    "detected": target_detected,
                    "center": target_center,
                    "frame_size": (w_frame, h_frame),
                }
                self.detection_signal.emit(detection_payload)

                try:
                    draw_fpv_osd(frame)

                    # Görüntüyü AQUILA arayüz formatına çevir
                    rgb_image = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    h, w, ch = rgb_image.shape
                    bytes_per_line = ch * w
                    convert_to_Qt_format = QImage(
                        rgb_image.data, w, h, bytes_per_line, QImage.Format_RGB888
                    )

                    # Görüntüyü HUD ekranına sığacak şekilde pürüzsüz ölçekle
                    p = convert_to_Qt_format.scaled(
                        config.VIDEO_DISPLAY_WIDTH,
                        config.VIDEO_DISPLAY_HEIGHT,
                        Qt.KeepAspectRatio,
                        Qt.SmoothTransformation,
                    )
                    self.change_pixmap_signal.emit(p)
                except Exception:
                    logging.getLogger("AquilaGCS").exception(
                        "VideoThread: OSD/Qt donusumu veya sinyal hatasi; dongu surer."
                    )
        try:
            video_sock.close()
        except OSError:
            pass


class TelemetryThread(QThread):
    """Unity telemetrisini UDP üzerinden okur; arayüz donmaz (port config.TELEMETRY_UDP_PORT)."""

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

        while True:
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
                    and (time.monotonic() - self.last_packet_ts) > config.TELEMETRY_LINK_DEAD_SEC
                ):
                    self.is_connected = False
                    self.connection_signal.emit(False)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            except OSError:
                break
            except Exception as exc:
                logging.getLogger("AquilaGCS").exception(
                    "TelemetryThread: beklenmeyen hata (dongu surer): %s", exc
                )
                time.sleep(0.05)
        try:
            sock.close()
        except OSError:
            pass


# --- ANA ARAYÜZ (KOMUTA MERKEZİ VİTRİNİ) ---
class AquilaGCS(QMainWindow):
    hss_data_signal = Signal(object)
    hss_status_signal = Signal(str)
    competition_log_signal = Signal(str)  # arka plan thread'lerinden UI log'una güvenli geçiş
    rivals_signal = Signal(object)  # list[RivalUav] — /api/telemetri_gonder cevabı

    def __init__(self):
        super().__init__()
        self.is_armed = False
        self.ai_tracking_active = False
        self.server_online = False
        self.server_time_offset_ms = None
        self.last_control_sent = (None, None)
        self.latest_qr_data = ""
        self.competition_manager = None
        self._qr_highlight_rows = set()
        self._data_flow_cut_logged = False
        base_url = os.getenv("AQUILA_API_BASE_URL", config.COMPETITION_API_BASE_URL_DEFAULT).strip()
        self.rivals = []
        try:
            self.competition_manager = CompetitionManager(
                base_url=base_url,
                log=self.competition_log_signal.emit,
                on_rivals=self.rivals_signal.emit,
                takim_numarasi=config.COMPETITION_TEAM_NUMBER,
            )
        except Exception as exc:
            logging.getLogger("AquilaGCS").error("CompetitionManager init failed: %s", exc)
        self.hss_zones = []
        self._path_target_lat = None
        self._path_target_lon = None
        self._last_corridor_uav = None
        self.latest_aircraft_lat = None
        self.latest_aircraft_lon = None
        self.hss_threat_active = False
        self.flight_track_history = []
        self.user_waypoints = []
        self.flight_area_bounds = {
            "min_lat": config.GEOFENCE_MIN_LAT,
            "max_lat": config.GEOFENCE_MAX_LAT,
            "min_lon": config.GEOFENCE_MIN_LON,
            "max_lon": config.GEOFENCE_MAX_LON,
        }
        self._data_flow_alive = False
        self._last_corridor_polyline = []
        self._guided_route_active = False
        self._guided_route_points = []
        self._guided_route_idx = 0
        self._tts_engine = None
        self.control_addr = config.control_udp_addr()
        self.control_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.master = mavutil.mavlink_connection(config.mavlink_out_connection())
        self.master.target_system = config.MAVLINK_TARGET_SYSTEM
        self.master.target_component = config.MAVLINK_TARGET_COMPONENT

        # Pencere Ayarları
        self.setWindowTitle("AQUILA Tactical Suite - Ground Control Station")
        self.resize(config.GCS_WINDOW_WIDTH, config.GCS_WINDOW_HEIGHT)

        # Modern dark-navy tema
        self.setStyleSheet("""
            QMainWindow, QWidget {
                background-color: #0d1b2a;
                color: #e0e1dd;
                font-family: 'Segoe UI', 'Consolas', sans-serif;
            }
            QGroupBox {
                border: 1px solid #415a77;
                border-radius: 10px;
                background-color: #1b263b;
                margin-top: 12px;
                padding-top: 10px;
                font-size: 13px;
                font-weight: bold;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 4px 0 4px;
                color: #e0e1dd;
            }
            QFrame#headerBar {
                background-color: #1b263b;
                border: 1px solid #415a77;
                border-radius: 12px;
            }
            QLabel#titleMain {
                color: #e0e1dd;
                font-size: 14px;
                font-weight: bold;
            }
            QLabel#titleSub {
                color: #fca311;
                font-size: 9px;
                letter-spacing: 1px;
            }
            QLabel#statusLabel {
                color: #8ecae6;
                font-size: 13px;
                font-weight: 600;
            }
            QLabel#hssStatusLabel {
                color: #8ecae6;
                font-size: 12px;
                font-weight: 700;
            }
            QLabel#clockLabel {
                color: #fca311;
                font-size: 14px;
                font-weight: bold;
            }
            QLabel#serverStatusLabel {
                color: #e0e1dd;
                font-size: 12px;
                font-weight: 700;
            }
            QLabel#serverIndicator {
                background-color: #d00000;
                border: 1px solid #ff6b6b;
                border-radius: 6px;
                min-width: 12px;
                max-width: 12px;
                min-height: 12px;
                max-height: 12px;
            }
            QLabel.metricLabel {
                color: #e0e1dd;
                font-size: 12px;
                font-weight: 600;
            }
            QProgressBar {
                border: 1px solid #415a77;
                border-radius: 8px;
                text-align: center;
                color: #e0e1dd;
                background-color: #0d1b2a;
                height: 20px;
                font-weight: bold;
            }
            QProgressBar::chunk {
                background-color: #fca311;
            }
            QLCDNumber {
                border: 1px solid #415a77;
                border-radius: 8px;
                background-color: #0d1b2a;
                color: #8ecae6;
            }
            QDial {
                background-color: #1b263b;
            }
            QTextEdit {
                background-color: #0d1b2a;
                color: #e0e1dd;
                border: 1px solid #415a77;
                border-radius: 10px;
                font-size: 13px;
            }
            QTextEdit#telemetryLogView {
                background-color: #020409;
                color: #ffffff;
                border: 1px solid #415a77;
                border-radius: 10px;
                font-family: Consolas, 'Courier New', monospace;
                font-size: 12px;
            }
            QPushButton {
                background-color: #415a77;
                color: #e0e1dd;
                border: none;
                border-radius: 10px;
                padding: 7px 9px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #778da9;
                color: #ffffff;
            }
            QPushButton#dangerButton {
                background-color: #9d0208;
                color: #fff0f0;
            }
            QPushButton#dangerButton:hover {
                background-color: #d00000;
            }
            QPushButton#accentButton {
                background-color: #fca311;
                color: #102030;
            }
            QPushButton#accentButton:hover {
                background-color: #ffba42;
            }
            QPushButton#modeButton, QPushButton#altitudeButton {
                background-color: #25364f;
                color: #e0e1dd;
                border: 1px solid #415a77;
                border-radius: 8px;
                padding: 6px 8px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton#modeButton:hover, QPushButton#altitudeButton:hover {
                background-color: #2f4564;
                border-color: #5d7ea8;
            }
            QPushButton#modeButton:checked, QPushButton#altitudeButton:checked {
                background-color: #00b4d8;
                color: #102030;
                border: 1px solid #4cc9f0;
            }
            QLabel#connectionText {
                color: #8ecae6;
                font-size: 12px;
                font-weight: 700;
            }
            QLabel#connectionIndicator {
                background-color: #d00000;
                border: 1px solid #ff6b6b;
                border-radius: 6px;
                min-width: 12px;
                max-width: 12px;
                min-height: 12px;
                max-height: 12px;
            }
            QScrollArea#rightScrollArea {
                border: none;
                background-color: transparent;
            }
            QTabWidget::pane {
                border: 1px solid #415a77;
                border-radius: 10px;
                background-color: #0d1b2a;
                margin-top: 4px;
            }
            QTabBar::tab {
                background: #1b263b;
                color: #8ecae6;
                border: 1px solid #415a77;
                border-bottom: none;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                padding: 7px 12px;
                margin-right: 4px;
                font-size: 12px;
                font-weight: 700;
            }
            QTabBar::tab:selected {
                background: #25364f;
                color: #00b4d8;
            }
            QTabBar::tab:hover:!selected {
                background: #23344d;
                color: #b7d4e8;
            }
            QLabel.dynamicData {
                color: #8ecae6;
                font-size: 12px;
                font-weight: 600;
                padding: 2px 0px;
            }
            QPushButton#leftArmButton {
                background-color: #fca311;
                color: #102030;
                border: 1px solid #ffba42;
                border-radius: 11px;
                padding: 14px 12px;
                font-size: 16px;
                font-weight: 800;
            }
            QPushButton#leftArmButton:hover {
                background-color: #ffba42;
            }
            QTableWidget#enemyTable {
                background-color: #102030;
                border: 1px solid #415a77;
                border-radius: 10px;
                gridline-color: #2f4564;
                color: #00d084;
                selection-background-color: #25364f;
                selection-color: #fca311;
            }
            QHeaderView::section {
                background-color: #1b263b;
                color: #fca311;
                border: none;
                border-bottom: 1px solid #415a77;
                padding: 5px;
                font-size: 11px;
                font-weight: 700;
            }
            QScrollBar:vertical {
                background: #102030;
                width: 12px;
                margin: 2px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical {
                background: #415a77;
                min-height: 28px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical:hover {
                background: #5d7ea8;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                background: transparent;
            }
        """)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(10)

        # --- HEADER ---
        header = QFrame()
        header.setObjectName("headerBar")
        header.setMinimumHeight(56)
        header.setMaximumHeight(64)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 4, 10, 4)
        header_layout.setSpacing(8)

        logo_label = QLabel()
        logo_pixmap = QPixmap("logo_aquila.jpeg")
        if not logo_pixmap.isNull():
            logo_label.setPixmap(
                logo_pixmap.scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        else:
            logo_label.setText("AQ")
            logo_label.setAlignment(Qt.AlignCenter)
            logo_label.setFixedSize(28, 28)
            logo_label.setStyleSheet(
                "background-color:#415a77; border-radius:8px; color:#e0e1dd; font-weight:bold;"
            )
        logo_label.setFixedSize(28, 28)
        header_layout.addWidget(logo_label)

        title_layout = QVBoxLayout()
        title_layout.setSpacing(0)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_main = QLabel("AQUILA TACTICAL SUITE")
        title_main.setObjectName("titleMain")
        title_sub = QLabel("GROUND CONTROL STATION")
        title_sub.setObjectName("titleSub")
        title_layout.addWidget(title_main)
        title_layout.addWidget(title_sub)
        header_layout.addLayout(title_layout)
        header_layout.addStretch()

        status_layout = QVBoxLayout()
        status_layout.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        status_layout.setSpacing(1)
        connection_layout = QHBoxLayout()
        connection_layout.setSpacing(6)
        connection_layout.setContentsMargins(0, 0, 0, 0)
        self.connection_text_label = QLabel("BAĞLANTI:")
        self.connection_text_label.setObjectName("connectionText")
        self.connection_indicator = QLabel()
        self.connection_indicator.setObjectName("connectionIndicator")
        self.connection_indicator.setFixedSize(12, 12)
        connection_layout.addWidget(self.connection_text_label)
        connection_layout.addWidget(self.connection_indicator)
        connection_layout.addStretch()
        server_layout = QHBoxLayout()
        server_layout.setSpacing(6)
        server_layout.setContentsMargins(0, 0, 0, 0)
        self.server_status_label = QLabel("SERVER: OFFLINE")
        self.server_status_label.setObjectName("serverStatusLabel")
        self.server_indicator = QLabel()
        self.server_indicator.setObjectName("serverIndicator")
        self.server_indicator.setFixedSize(12, 12)
        server_layout.addWidget(self.server_status_label)
        server_layout.addWidget(self.server_indicator)
        server_layout.addStretch()
        self.clock_label = QLabel("00:00:00")
        self.clock_label.setObjectName("clockLabel")
        self.gps_status_label = QLabel("GPS STATUS: FIXED")
        self.gps_status_label.setObjectName("statusLabel")
        self.hss_status_label = QLabel("HSS_STATUS: HSS Pasif")
        self.hss_status_label.setObjectName("hssStatusLabel")
        self.qr_status_label = QLabel("QR: Arama Devam Ediyor...")
        self.qr_status_label.setObjectName("statusLabel")
        status_layout.addLayout(connection_layout)
        status_layout.addLayout(server_layout)
        status_layout.addWidget(self.clock_label, alignment=Qt.AlignRight)
        status_layout.addWidget(self.gps_status_label, alignment=Qt.AlignRight)
        status_layout.addWidget(self.hss_status_label, alignment=Qt.AlignRight)
        status_layout.addWidget(self.qr_status_label, alignment=Qt.AlignRight)
        header_layout.addLayout(status_layout)

        root_layout.addWidget(header)

        # --- ANA 3 SÜTUN ---
        main_layout = QHBoxLayout()
        main_layout.setSpacing(10)
        root_layout.addLayout(main_layout)

        # --- SOL: TELEMETRİ PANELİ ---
        left_panel = QGroupBox("TELEMETRY")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setSpacing(10)

        flight_modes_group = QGroupBox("UÇUŞ MODLARI")
        flight_modes_layout = QVBoxLayout(flight_modes_group)
        flight_modes_layout.setContentsMargins(10, 12, 10, 10)
        flight_modes_layout.setSpacing(6)
        self.flight_mode_buttons = QButtonGroup(self)
        self.flight_mode_buttons.setExclusive(True)
        for mode_name in ["FBWA", "AUTO", "GUIDED", "MANUAL"]:
            mode_button = QPushButton(mode_name)
            mode_button.setObjectName("modeButton")
            mode_button.setCheckable(True)
            mode_button.setMinimumHeight(34)
            self.flight_mode_buttons.addButton(mode_button)
            flight_modes_layout.addWidget(mode_button)
        checked_mode = self.flight_mode_buttons.buttons()[0]
        checked_mode.setChecked(True)
        for mode_button in self.flight_mode_buttons.buttons():
            mode_button.clicked.connect(
                lambda checked=False, btn=mode_button: self.set_flight_mode(btn.text())
            )

        aircraft_group = QGroupBox("AIRCRAFT SYSTEMS")
        aircraft_layout = QGridLayout(aircraft_group)
        aircraft_layout.setContentsMargins(10, 12, 10, 10)
        aircraft_layout.setHorizontalSpacing(8)
        aircraft_layout.setVerticalSpacing(8)

        heading_label = QLabel("HEADING")
        heading_label.setProperty("class", "metricLabel")
        self.heading_dial = QDial()
        self.heading_dial.setRange(0, 359)
        self.heading_dial.setValue(72)
        self.heading_dial.setNotchesVisible(True)
        self.heading_dial.setEnabled(False)
        self.heading_lcd = QLCDNumber()
        self.heading_lcd.setDigitCount(3)
        self.heading_lcd.display(72)
        self.heading_lcd.setSegmentStyle(QLCDNumber.Flat)
        aircraft_layout.addWidget(heading_label, 0, 0, 1, 2)
        aircraft_layout.addWidget(self.heading_dial, 1, 0)
        aircraft_layout.addWidget(self.heading_lcd, 1, 1)

        battery_label = QLabel("BATTERY %")
        battery_label.setProperty("class", "metricLabel")
        self.battery_bar = QProgressBar()
        self.battery_bar.setRange(0, 100)
        self.battery_bar.setValue(82)
        self.battery_bar.setFormat("%v%")
        aircraft_layout.addWidget(battery_label, 2, 0, 1, 2)
        aircraft_layout.addWidget(self.battery_bar, 3, 0, 1, 2)

        flight_group = QGroupBox("FLIGHT DATA")
        flight_layout = QVBoxLayout(flight_group)
        flight_layout.setContentsMargins(10, 12, 10, 10)
        flight_layout.setSpacing(8)

        altitude_label = QLabel("ALTITUDE")
        altitude_label.setProperty("class", "metricLabel")
        self.altitude_lcd = QLCDNumber()
        self.altitude_lcd.setDigitCount(6)
        self.altitude_lcd.display(1250)
        self.altitude_lcd.setMinimumHeight(70)
        self.altitude_lcd.setSegmentStyle(QLCDNumber.Flat)

        airspeed_label = QLabel("AIRSPEED")
        airspeed_label.setProperty("class", "metricLabel")
        self.airspeed_bar = QProgressBar()
        self.airspeed_bar.setRange(0, config.AIRSPEED_BAR_MAX)
        self.airspeed_bar.setValue(175)
        self.airspeed_bar.setFormat("%v kt")

        flight_layout.addWidget(altitude_label)
        flight_layout.addWidget(self.altitude_lcd)
        flight_layout.addWidget(airspeed_label)
        flight_layout.addWidget(self.airspeed_bar)

        left_layout.addWidget(flight_modes_group)
        left_layout.addWidget(aircraft_group)
        left_layout.addWidget(flight_group)
        dynamic_data_group = QGroupBox("DİNAMİK VERİLER")
        dynamic_data_layout = QVBoxLayout(dynamic_data_group)
        dynamic_data_layout.setContentsMargins(10, 12, 10, 10)
        dynamic_data_layout.setSpacing(3)
        self.dynamic_roll = QLabel("Roll: 0.0°")
        self.dynamic_pitch = QLabel("Pitch: 0.0°")
        self.dynamic_yaw = QLabel("Yaw: 0.0°")
        self.dynamic_gps = QLabel("GPS: No Fix")
        self.dynamic_range = QLabel("Menzil: 0m")
        for dynamic_label in [
            self.dynamic_roll,
            self.dynamic_pitch,
            self.dynamic_yaw,
            self.dynamic_gps,
            self.dynamic_range,
        ]:
            dynamic_label.setObjectName("dynamicData")
            dynamic_data_layout.addWidget(dynamic_label)
        left_layout.addWidget(dynamic_data_group)
        self.btn_arm = QPushButton("ARM / DISARM")
        self.btn_arm.setObjectName("leftArmButton")
        self.arm_default_style = (
            "background-color: #fca311; color: #102030; border: 1px solid #ffba42;"
        )
        self.arm_armed_style = (
            "background-color: #d00000; color: #ffffff; border: 1px solid #ff6b6b;"
        )
        self.btn_arm.setStyleSheet(self.arm_default_style)
        self.btn_arm.setMinimumHeight(72)
        self.btn_arm.clicked.connect(self.toggle_arm)
        left_layout.addWidget(self.btn_arm)
        left_layout.addStretch()
        main_layout.addWidget(left_panel, stretch=1)

        # --- MERKEZ: TAKTİKSEL HUD ---
        self.center_tabs = QTabWidget()
        self.center_tabs.setDocumentMode(True)

        visor_tab = QWidget()
        visor_layout = QVBoxLayout(visor_tab)
        visor_layout.setContentsMargins(6, 6, 6, 6)
        self.video_label = QLabel("VİDEO SİNYALİ BEKLENİYOR...")
        self.video_label.setAlignment(Qt.AlignCenter)
        self.video_label.setStyleSheet(
            "border: 1px solid #8ecae6; border-radius: 10px; background-color: #0d1b2a; color: #e0e1dd; font-size: 20px;"
        )
        self.video_label.setMinimumSize(config.VIDEO_LABEL_MIN_WIDTH, config.VIDEO_LABEL_MIN_HEIGHT)
        visor_layout.addWidget(self.video_label)
        self.qr_toast_label = QLabel("", self.video_label)
        self.qr_toast_label.setStyleSheet(
            "background-color: rgba(0, 212, 132, 220); color: #102030; "
            "border: 1px solid #4dffb8; border-radius: 8px; padding: 6px 10px; font-weight: 700;"
        )
        self.qr_toast_label.hide()
        self.qr_toast_timer = QTimer(self)
        self.qr_toast_timer.setSingleShot(True)
        self.qr_toast_timer.timeout.connect(self.qr_toast_label.hide)
        self.server_time_label = QLabel("Sunucu Saati: --:--:--.---")
        self.server_time_label.setStyleSheet(
            "color:#00d084; font-size:12px; font-weight:700; padding-left:6px;"
        )
        visor_layout.addWidget(self.server_time_label, alignment=Qt.AlignLeft)

        map_tab = QWidget()
        map_layout = QVBoxLayout(map_tab)
        map_layout.setContentsMargins(6, 6, 6, 6)
        if WEBENGINE_AVAILABLE:
            self.map_view = QWebEngineView()
            map_layout.addWidget(self.map_view)
            self._setup_leaflet_map()
        else:
            self.map_view = None
            webengine_warning = QLabel(
                "HATA: WebEngine Motoru Bulunamadı. Lütfen ortamı kontrol edin."
            )
            webengine_warning.setAlignment(Qt.AlignCenter)
            webengine_warning.setStyleSheet("color:#ff1f1f; font-size:20px; font-weight:800;")
            map_layout.addWidget(webengine_warning)

        self.center_tabs.addTab(visor_tab, "CANLI VİZÖR")
        self.center_tabs.addTab(map_tab, "TAKTİKSEL HARİTA")
        main_layout.addWidget(self.center_tabs, stretch=8)

        # --- SAĞ: GÖREV VE TAKTİK PANEL ---
        right_layout = QVBoxLayout()
        right_layout.setSpacing(10)
        main_layout.addLayout(right_layout, stretch=1)

        right_scroll = QScrollArea()
        right_scroll.setObjectName("rightScrollArea")
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right_scroll.setMinimumWidth(220)
        right_scroll.setMaximumWidth(300)
        right_scroll_content = QWidget()
        right_scroll_layout = QVBoxLayout(right_scroll_content)
        right_scroll_layout.setContentsMargins(0, 0, 6, 0)
        right_scroll_layout.setSpacing(10)
        right_scroll.setWidget(right_scroll_content)

        nav_group = QGroupBox("NAVİGASYON VE İRTİFA")
        nav_layout = QVBoxLayout(nav_group)
        nav_layout.setSpacing(8)
        nav_altitude_layout = QHBoxLayout()
        nav_altitude_layout.setSpacing(6)
        self.altitude_buttons = QButtonGroup(self)
        self.altitude_buttons.setExclusive(True)
        for altitude_text in ["30m", "50m", "70m", "100m"]:
            altitude_button = QPushButton(altitude_text)
            altitude_button.setObjectName("altitudeButton")
            altitude_button.setCheckable(True)
            altitude_button.setMinimumHeight(32)
            self.altitude_buttons.addButton(altitude_button)
            altitude_button.clicked.connect(
                lambda checked=False, alt=altitude_text: self.set_target_altitude(
                    alt.replace("m", "")
                )
            )
            nav_altitude_layout.addWidget(altitude_button)
        default_altitude = self.altitude_buttons.buttons()[1]
        default_altitude.setChecked(True)
        nav_layout.addLayout(nav_altitude_layout)
        self.btn_set_wp = QPushButton("Hedefe Git (Set WP)")
        self.btn_guided_corridor = QPushButton("Koridor GUIDED (MAVLink)")
        self.btn_guided_corridor.setObjectName("accentButton")
        self.btn_safe_zone = QPushButton("Güvenli Alan Çiz")
        self.btn_set_wp.clicked.connect(self.set_waypoint)
        self.btn_guided_corridor.clicked.connect(self.push_corridor_route_guided)
        self.btn_safe_zone.clicked.connect(self.draw_safe_zone)
        nav_layout.addWidget(self.btn_set_wp)
        nav_layout.addWidget(self.btn_guided_corridor)
        nav_layout.addWidget(self.btn_safe_zone)

        mission_group = QGroupBox("MISSION CONTROLS")
        mission_layout = QVBoxLayout(mission_group)
        mission_layout.setSpacing(8)

        self.btn_takeoff = QPushButton("TAKE OFF")
        mission_layout.addWidget(self.btn_takeoff)
        self.btn_land = QPushButton("LAND")
        mission_layout.addWidget(self.btn_land)
        self.btn_rtl = QPushButton("RTL (HOME)")
        mission_layout.addWidget(self.btn_rtl)
        self.btn_auto_pilot = QPushButton("AUTO-PILOT")
        mission_layout.addWidget(self.btn_auto_pilot)

        tactical_group = QGroupBox("TACTICAL SYSTEMS")
        tactical_layout = QVBoxLayout(tactical_group)
        tactical_layout.setSpacing(8)
        self.btn_kamikaze = QPushButton("KAMIKAZE")
        self.btn_kamikaze.setObjectName("dangerButton")
        tactical_layout.addWidget(self.btn_kamikaze)
        self.btn_missile = QPushButton("MISSILE ENGAGE")
        self.btn_missile.setObjectName("dangerButton")
        tactical_layout.addWidget(self.btn_missile)
        self.btn_follow = QPushButton("FOLLOW ME")
        tactical_layout.addWidget(self.btn_follow)
        self.btn_ai_tracking = QPushButton("AI TRACKING")
        self.ai_default_style = "background-color: #415a77; color: #e0e1dd;"
        self.ai_active_style = "background-color: #00b4d8; color: #102030;"
        self.btn_ai_tracking.setStyleSheet(self.ai_default_style)
        tactical_layout.addWidget(self.btn_ai_tracking)
        self.btn_scene_refresh = QPushButton("SCENE REFRESH")
        self.btn_scene_patrol = QPushButton("SCENE: PATROL")
        self.btn_scene_alert = QPushButton("SCENE: ALERT")
        self.btn_scene_evasion = QPushButton("SCENE: EVASION")
        tactical_layout.addWidget(self.btn_scene_refresh)
        tactical_layout.addWidget(self.btn_scene_patrol)
        tactical_layout.addWidget(self.btn_scene_alert)
        tactical_layout.addWidget(self.btn_scene_evasion)

        self.log_ekrani = QTextEdit()
        self.log_ekrani.setReadOnly(True)
        self.log_ekrani.setPlaceholderText("AQUILA log stream online...")
        self.log_ekrani.setMinimumHeight(160)
        self.right_tabs = QTabWidget()
        self.right_tabs.setMinimumHeight(280)

        qr_tab = QWidget()
        qr_layout = QVBoxLayout(qr_tab)
        qr_layout.setContentsMargins(6, 6, 6, 6)
        qr_layout.setSpacing(6)
        self.qr_table = QTableWidget(0, 4)
        self.qr_table.setHorizontalHeaderLabels(
            ["Zaman Damgası", "Payload (Veri)", "İHA Konumu (Lat/Lon)", "Durum"]
        )
        self.qr_table.verticalHeader().setVisible(False)
        self.qr_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.qr_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.qr_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.qr_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.qr_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.qr_table.setSelectionBehavior(QTableWidget.SelectRows)
        qr_layout.addWidget(self.qr_table)

        telemetry_tab = QWidget()
        telemetry_layout = QVBoxLayout(telemetry_tab)
        telemetry_layout.setContentsMargins(6, 6, 6, 6)
        telemetry_layout.setSpacing(6)
        self.telemetry_log = QTextEdit()
        self.telemetry_log.setObjectName("telemetryLogView")
        self.telemetry_log.setReadOnly(True)
        self.telemetry_log.setPlaceholderText("Telemetry uplink log...")
        telemetry_layout.addWidget(self.telemetry_log)

        self.right_tabs.addTab(qr_tab, "QR OKUYUCU")
        self.right_tabs.addTab(telemetry_tab, "TELEMETRİ LOG")
        self.center_tabs.addTab(qr_tab, "QR OKUYUCU")
        self.center_tabs.addTab(telemetry_tab, "TELEMETRİ LOG")

        enemy_group = QGroupBox("RAKİP İHA LİSTESİ")
        enemy_layout = QVBoxLayout(enemy_group)
        enemy_layout.setContentsMargins(8, 10, 8, 8)
        enemy_layout.setSpacing(6)
        self.enemy_table = QTableWidget(0, 4)
        self.enemy_table.setObjectName("enemyTable")
        self.enemy_table.setHorizontalHeaderLabels(["ID", "Enlem", "Boylam", "İrtifa"])
        self.enemy_table.verticalHeader().setVisible(False)
        self.enemy_table.horizontalHeader().setStretchLastSection(True)
        self.enemy_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.enemy_table.setAlternatingRowColors(False)
        self.enemy_table.setMaximumHeight(150)
        self.enemy_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.enemy_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.enemy_table.setShowGrid(True)
        enemy_layout.addWidget(self.enemy_table)
        right_scroll_layout.addWidget(nav_group)
        right_scroll_layout.addWidget(mission_group)
        right_scroll_layout.addWidget(tactical_group)
        right_scroll_layout.addWidget(enemy_group)
        right_scroll_layout.addWidget(self.log_ekrani)
        right_scroll_layout.addStretch()
        right_layout.addWidget(right_scroll)

        # --- SİSTEMİ ATEŞLE ---
        self.thread = VideoThread()
        self.thread.ai_enabled = self.ai_tracking_active
        self.thread.change_pixmap_signal.connect(self.update_image)
        self.thread.log_signal.connect(self.update_log)
        self.thread.detection_signal.connect(self.handle_detection_update)
        self.thread.qr_data_signal.connect(self.handle_qr_data_update)
        self.thread.start()

        self.telemetry_thread = TelemetryThread()
        self.telemetry_thread.telemetry_signal.connect(self.update_telemetry_ui)
        self.telemetry_thread.connection_signal.connect(self.set_connection_status)
        self.telemetry_thread.log_signal.connect(self.update_log)
        self.telemetry_thread.start()

        self.btn_takeoff.clicked.connect(self.command_takeoff)
        self.btn_land.clicked.connect(self.command_land)
        self.btn_rtl.clicked.connect(self.command_rtl)
        self.btn_ai_tracking.clicked.connect(self.toggle_ai)
        self.btn_kamikaze.clicked.connect(self.start_kamikaze)
        self.btn_scene_refresh.clicked.connect(self.refresh_tactical_scene)
        self.btn_scene_patrol.clicked.connect(lambda: self.set_tactical_scene("patrol"))
        self.btn_scene_alert.clicked.connect(lambda: self.set_tactical_scene("alert"))
        self.btn_scene_evasion.clicked.connect(lambda: self.set_tactical_scene("evasion"))

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(config.CLOCK_TICK_MS)
        self.update_clock()
        self.map_refresh_timer = QTimer(self)
        self.map_refresh_timer.timeout.connect(self._publish_telemetry_to_map)
        self.map_refresh_timer.start(config.MAP_TELEMETRY_REFRESH_MS)
        self._corridor_recompute_timer = QTimer(self)
        self._corridor_recompute_timer.setSingleShot(True)
        self._corridor_recompute_timer.timeout.connect(self._publish_prediction_overlay)
        self._guided_route_timer = QTimer(self)
        self._guided_route_timer.setInterval(config.GUIDED_ROUTE_TIMER_MS)
        self._guided_route_timer.timeout.connect(self._guided_route_tick)

        self.set_connection_status(False)
        self.hss_data_signal.connect(self.set_hss_zones)
        self.hss_status_signal.connect(self._set_hss_status_text)
        self.competition_log_signal.connect(self.update_log)
        self.rivals_signal.connect(self.handle_rivals_update)
        if self.competition_manager is not None:
            self.competition_manager.start_hss_koordinat_polling(
                interval_sec=config.HSS_POLL_INTERVAL_SEC,
                on_update=self.hss_data_signal.emit,
                on_status=self.hss_status_signal.emit,
            )
            user, password = config.competition_credentials()
            if user and password:
                self.competition_manager.start_session(user, password)
            else:
                self.update_log(
                    "[SUNUCU] AQUILA_API_USER / AQUILA_API_PASS tanımlı değil: "
                    "giriş ve telemetri gönderimi başlatılmadı."
                )
        self._setup_log_routing()
        if not WEBENGINE_AVAILABLE:
            QTimer.singleShot(
                150,
                lambda: QMessageBox.warning(
                    self,
                    "WebEngine Eksik",
                    "Lütfen PySide6-WebEngine kurulumunu kontrol edin",
                ),
            )

    def _setup_log_routing(self):
        self.ui_log_emitter = UiLogEmitter()
        self.ui_log_emitter.log_signal.connect(self.append_telemetry_log_entry)
        self.app_logger = logging.getLogger("TelemetryUploader")
        self.app_logger.setLevel(logging.INFO)
        self.app_logger.propagate = True
        self.qt_log_handler = QtLogHandler(self.ui_log_emitter)
        self.qt_log_handler.setLevel(logging.INFO)
        logging.getLogger().addHandler(self.qt_log_handler)
        if logging.getLogger().level > logging.INFO:
            logging.getLogger().setLevel(logging.INFO)
        self._stdout_original = sys.stdout
        self._stderr_original = sys.stderr
        sys.stdout = StreamToLogger(logging.getLogger("STDOUT"), logging.INFO)
        sys.stderr = StreamToLogger(logging.getLogger("STDERR"), logging.ERROR)

    def _setup_leaflet_map(self):
        profile = self.map_view.page().profile()
        profile.setHttpUserAgent("AQUILA_GCS_Teknofest_2026")
        if QWebEngineSettings is not None:
            wa = QWebEngineSettings.WebAttribute
            # Sayfa profili + view: file:// üzerinden HTTPS tile ve vendor/ yerel dosyalar
            for settings in (profile.settings(), self.map_view.settings()):
                settings.setAttribute(wa.LocalContentCanAccessRemoteUrls, True)
                settings.setAttribute(wa.LocalContentCanAccessFileUrls, True)
        self.map_bridge = MapBridge()
        self.map_bridge.logSignal.connect(self.update_log)
        self.map_channel = QWebChannel(self.map_view.page())
        self.map_channel.registerObject("bridge", self.map_bridge)
        self.map_view.page().setWebChannel(self.map_channel)
        self.map_view.loadFinished.connect(self._on_leaflet_loaded)
        self._map_file_ok = False
        self.load_map()

    def _map_html_abspath(self) -> str:
        """gui_main.py ile aynı dizindeki resources/map.html — mutlak yol (Windows güvenli)."""
        return str((Path(__file__).resolve().parent / "resources" / "map.html").resolve())

    def load_map(self) -> bool:
        """Haritayı resources/map.html üzerinden yükler; dosya yoksa uyarı verir (uygulama çökmez)."""
        if not WEBENGINE_AVAILABLE or self.map_view is None:
            return False
        path = self._map_html_abspath()
        map_path = Path(path)
        if not map_path.is_file():
            QMessageBox.warning(self, "Harita", "Harita dosyası bulunamadı!")
            self.update_log(f"[HARİTA] Harita dosyası bulunamadı: {path}")
            self._map_file_ok = False
            return False
        self._map_file_ok = True
        resolved = str(map_path.resolve())
        url = QUrl.fromLocalFile(resolved)
        if not url.isValid():
            self.update_log(f"[HARİTA] Geçersiz dosya URL'si: {path}")
            self._map_file_ok = False
            return False
        logging.getLogger("AquilaGCS").info("[HARİTA] Yükleniyor: %s", map_path.resolve())
        self.map_view.setUrl(url)
        return True

    def sync_map_settings(self):
        """config + flight_area_bounds ile JS tarafında geofence ve breadcrumb limitini günceller."""
        if (
            not WEBENGINE_AVAILABLE
            or self.map_view is None
            or not getattr(self, "_map_file_ok", False)
        ):
            return
        b = self.flight_area_bounds
        payload = {
            "minLat": float(b["min_lat"]),
            "maxLat": float(b["max_lat"]),
            "minLon": float(b["min_lon"]),
            "maxLon": float(b["max_lon"]),
            "breadcrumbMax": int(config.MAP_BREADCRUMB_MAX_POINTS),
        }
        js_obj = json.dumps(payload)
        try:
            self.map_view.page().runJavaScript(
                f"if (typeof applyAquilaMapConfig === 'function') applyAquilaMapConfig({js_obj});"
            )
        except Exception as exc:
            logging.getLogger("AquilaGCS").warning("sync_map_settings: %s", exc)

    def _on_leaflet_loaded(self, ok):
        if not ok:
            self.update_log("[HARITA] Leaflet haritası yüklenemedi.")
            if getattr(self, "_map_file_ok", False):
                QMessageBox.warning(self, "Harita", "Harita sayfası yüklenemedi.")
            return
        if not getattr(self, "_map_file_ok", False):
            return
        self.sync_map_settings()
        b = self.flight_area_bounds
        self.map_bridge.geofenceChanged.emit(
            float(b["min_lat"]),
            float(b["max_lat"]),
            float(b["min_lon"]),
            float(b["max_lon"]),
        )
        self._schedule_prediction_recompute(True)
        self._publish_telemetry_to_map()
        self._publish_waypoints_to_map()
        self._set_hss_status_text("Operasyon Alanı Daraltıldı | HSS Görünürlük Modu: YÜKSEK")

    def _schedule_prediction_recompute(self, immediate=False):
        if not WEBENGINE_AVAILABLE:
            return
        if immediate:
            self._corridor_recompute_timer.stop()
            QTimer.singleShot(0, self._publish_prediction_overlay)
        else:
            self._corridor_recompute_timer.stop()
            self._corridor_recompute_timer.start(config.CORRIDOR_RECOMPUTE_DEBOUNCE_MS)

    def _maybe_schedule_corridor_for_telemetry(self):
        if not self.hss_zones:
            return
        if self._path_target_lat is None or self._path_target_lon is None:
            return
        if self.latest_aircraft_lat is None or self.latest_aircraft_lon is None:
            return
        last = self._last_corridor_uav
        if last is not None:
            moved = self._haversine_m(
                last[0], last[1], self.latest_aircraft_lat, self.latest_aircraft_lon
            )
            if moved < config.CORRIDOR_TELEMETRY_MIN_MOVE_M:
                return
        self._schedule_prediction_recompute(False)

    def _publish_prediction_overlay(self):
        if not WEBENGINE_AVAILABLE or not hasattr(self, "map_bridge"):
            return
        if not getattr(self, "_map_file_ok", False):
            return
        try:
            overlay = compute_hss_corridor_overlay(
                self.hss_zones,
                self.latest_aircraft_lat,
                self.latest_aircraft_lon,
                self._path_target_lat,
                self._path_target_lon,
                self.flight_area_bounds,
            )
            if self._path_target_lat is not None and self._path_target_lon is not None:
                overlay["target"] = {
                    "lat": float(self._path_target_lat),
                    "lon": float(self._path_target_lon),
                }
            self.map_bridge.predictionOverlayChanged.emit(json.dumps(overlay))
            pl = overlay.get("pathPolyline") or []
            self._last_corridor_polyline = []
            for p in pl:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    continue
                try:
                    self._last_corridor_polyline.append([float(p[0]), float(p[1])])
                except (TypeError, ValueError):
                    continue
        except Exception as exc:
            logging.getLogger("AquilaGCS").error("Prediction overlay failed: %s", exc)
            return
        if self.latest_aircraft_lat is not None and self.latest_aircraft_lon is not None:
            self._last_corridor_uav = (self.latest_aircraft_lat, self.latest_aircraft_lon)

    def _publish_telemetry_to_map(self):
        if not hasattr(self, "map_bridge"):
            return
        if not getattr(self, "_map_file_ok", False):
            return
        if self.latest_aircraft_lat is None or self.latest_aircraft_lon is None:
            return
        self.map_bridge.telemetryChanged.emit(
            float(self.latest_aircraft_lat),
            float(self.latest_aircraft_lon),
            float(self.heading_dial.value()),
            self._get_active_flight_mode(),
        )

    def _publish_waypoints_to_map(self):
        if not hasattr(self, "map_bridge"):
            return
        if not getattr(self, "_map_file_ok", False):
            return
        try:
            self.map_bridge.waypointChanged.emit(json.dumps(self.user_waypoints))
        except Exception as exc:
            logging.getLogger("AquilaGCS").error("Waypoint map publish failed: %s", exc)

    def _set_data_flow_alive(self, alive):
        self._data_flow_alive = bool(alive)
        if hasattr(self, "map_bridge") and getattr(self, "_map_file_ok", False):
            try:
                self.map_bridge.dataFlowChanged.emit(bool(alive))
            except Exception as exc:
                logging.getLogger("AquilaGCS").error("Data flow map publish failed: %s", exc)
        if not self._data_flow_alive and getattr(self, "_guided_route_active", False):
            self._abort_guidance_mavlink(
                "Sunucu bağlantısı veya veri akışı kesildi. Koridor GUIDED komutları durduruldu.",
                voice=True,
            )

    # İşçiden gelen görüntüyü ekrana basar
    def update_image(self, qt_img):
        self.video_label.setPixmap(QPixmap.fromImage(qt_img))
        self._position_qr_toast()

    def toggle_arm(self):
        self.is_armed = not self.is_armed
        command_long_arm_disarm_send(self.master, self.is_armed)
        if self.is_armed:
            self.btn_arm.setText("DISARM")
            self.btn_arm.setStyleSheet(
                "background-color: #8b0000; color: #ffffff; border: 1px solid #ff6b6b;"
            )
            self.update_log("[SİSTEM] UYARI: UÇAK SİLAHLANDIRILDI (ARMED)!")
        else:
            self.btn_arm.setText("ARM / DISARM")
            self.btn_arm.setStyleSheet(self.arm_default_style)
            self.update_log("[SİSTEM] Uçak Güvenli Modda (DISARMED).")

    def set_flight_mode(self, mode_name):
        mode_map = self.master.mode_mapping()
        mode_id = mode_map.get(mode_name.upper()) if mode_map else None
        if mode_id is not None:
            self.master.set_mode(mode_id)
        else:
            self.update_log(f"[UÇUŞ KONTROL] Mod geçersiz veya desteklenmiyor: {mode_name}")
            return
        self.update_log(f"[UÇUŞ KONTROL] Mod değiştirildi: {mode_name}")

    def _latlon_in_kutsal_sinir(self, lat, lon):
        b = self.flight_area_bounds
        try:
            la = float(lat)
            lo = float(lon)
        except (TypeError, ValueError):
            return False
        return (b["min_lat"] <= la <= b["max_lat"]) and (b["min_lon"] <= lo <= b["max_lon"])

    def _polyline_in_kutsal_sinir(self, points):
        for pt in points:
            if len(pt) < 2:
                continue
            if not self._latlon_in_kutsal_sinir(pt[0], pt[1]):
                return False
        return True

    def _current_guidance_alt_m(self):
        td = getattr(self.thread, "telemetry_data", None) or {}
        for key in ("alt", "irtifa", "relative_alt"):
            v = td.get(key)
            if v is not None:
                try:
                    return float(v)
                except (TypeError, ValueError):
                    continue
        return config.GUIDED_DEFAULT_ALT_M

    def _operator_voice_alert(self, message):
        self.update_log(f"[SESLİ UYARI] {message}")
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONWARNING)
        except Exception:
            QApplication.beep()
        if self._tts_engine is False:
            return
        if self._tts_engine is None:
            try:
                from PySide6.QtTextToSpeech import QTextToSpeech

                self._tts_engine = QTextToSpeech(self)
            except Exception:
                self._tts_engine = False
                return
        try:
            self._tts_engine.say(str(message))
        except Exception:
            self._tts_engine = False

    def _send_set_position_target_global_int(self, lat, lon, alt_m):
        set_position_target_global_int_send(self.master, lat, lon, alt_m)

    def _trim_corridor_polyline_for_guidance(self, poly):
        out = [
            [float(p[0]), float(p[1])] for p in poly if isinstance(p, (list, tuple)) and len(p) >= 2
        ]
        while (
            len(out) >= 2
            and self.latest_aircraft_lat is not None
            and self.latest_aircraft_lon is not None
        ):
            d0 = self._haversine_m(
                out[0][0], out[0][1], self.latest_aircraft_lat, self.latest_aircraft_lon
            )
            if d0 < config.GUIDED_TRIM_START_RADIUS_M:
                out = out[1:]
            else:
                break
        return out

    def _abort_guidance_mavlink(self, reason, voice=False):
        self._guided_route_active = False
        self._guided_route_timer.stop()
        if voice:
            self._operator_voice_alert(reason)
        else:
            self.update_log(f"[GUIDED] {reason}")

    def _send_current_guided_position_target(self):
        if not self._guided_route_active:
            return
        if not self._data_flow_alive:
            self._abort_guidance_mavlink(
                "Veri akışı kesildi. SET_POSITION_TARGET gönderimi durduruldu.",
                voice=True,
            )
            return
        if self._guided_route_idx >= len(self._guided_route_points):
            self._abort_guidance_mavlink("Koridor rotası tamamlandı.", voice=False)
            return
        lat, lon = self._guided_route_points[self._guided_route_idx]
        if not self._latlon_in_kutsal_sinir(lat, lon):
            self._abort_guidance_mavlink(
                "Hedef kutsal sınırın dışında. SET_POSITION_TARGET gönderimi durduruldu.",
                voice=True,
            )
            return
        self._send_set_position_target_global_int(lat, lon, self._current_guidance_alt_m())

    def _guided_route_tick(self):
        if not self._guided_route_active:
            self._guided_route_timer.stop()
            return
        if not self._data_flow_alive:
            self._abort_guidance_mavlink(
                "Sunucu bağlantısı veya veri akışı kesildi. Koridor GUIDED durduruldu.",
                voice=True,
            )
            return
        if self.latest_aircraft_lat is None or self.latest_aircraft_lon is None:
            self._abort_guidance_mavlink("GPS yok. Koridor GUIDED durduruldu.", voice=True)
            return
        if not self._latlon_in_kutsal_sinir(self.latest_aircraft_lat, self.latest_aircraft_lon):
            self._abort_guidance_mavlink(
                "İHA kutsal sınırın dışında. SET_POSITION_TARGET gönderimi durduruldu.",
                voice=True,
            )
            return
        if self._guided_route_idx >= len(self._guided_route_points):
            self._abort_guidance_mavlink("Koridor rotası tamamlandı.", voice=False)
            return
        tgt = self._guided_route_points[self._guided_route_idx]
        dist = self._haversine_m(self.latest_aircraft_lat, self.latest_aircraft_lon, tgt[0], tgt[1])
        if dist < config.GUIDED_ARRIVAL_RADIUS_M:
            self._guided_route_idx += 1
            if self._guided_route_idx >= len(self._guided_route_points):
                self._abort_guidance_mavlink("Koridor rotası tamamlandı.", voice=False)
                return
        self._send_current_guided_position_target()

    def push_corridor_route_guided(self):
        """Son hesaplanan koridor polilinını GUIDED modda SET_POSITION_TARGET_GLOBAL_INT ile uygular."""
        if getattr(self, "_guided_route_active", False):
            self._abort_guidance_mavlink("Önceki koridor görevi sonlandırıldı.", voice=False)
        if not self._data_flow_alive:
            self._operator_voice_alert("Veri akışı yok. SET_POSITION_TARGET gönderilmedi.")
            self.update_log("[GUIDED] Veri akışı kapalı — komut gönderilmedi.")
            return
        raw = list(self._last_corridor_polyline or [])
        if len(raw) < 2:
            self._operator_voice_alert("Hesaplanan koridor rotası yok.")
            self.update_log("[GUIDED] Geçerli koridor polilinı yok (en az 2 nokta).")
            return
        pts = self._trim_corridor_polyline_for_guidance(raw)
        if len(pts) < 1:
            self._operator_voice_alert("Koridor rotası geçersiz.")
            self.update_log("[GUIDED] Rota kırpıldıktan sonra nokta kalmadı.")
            return
        if not self._polyline_in_kutsal_sinir(pts):
            self._operator_voice_alert("Rota kutsal sınırın dışına çıkıyor. Komutlar gönderilmedi.")
            self.update_log(
                "[GUIDED] Rota kutsal sınır (geofence) dışında — SET_POSITION_TARGET iptal."
            )
            return
        self.set_flight_mode("GUIDED")
        self._guided_route_points = pts
        self._guided_route_idx = 0
        self._guided_route_active = True
        self._guided_route_timer.start()
        self.update_log(
            f"[GUIDED] Koridor rotası başlatıldı ({len(pts)} hedef). SET_POSITION_TARGET_GLOBAL_INT."
        )
        self._send_current_guided_position_target()

    def command_takeoff(self):
        self.update_log("[GÖREV] Otonom Kalkış (TAKE OFF) komutu gönderildi...")

    def command_land(self):
        self.update_log("[GÖREV] İniş (LAND) prosedürü devrede...")

    def command_rtl(self):
        self.update_log("[GÖREV] RTL (Eve Dönüş) aktif. İlk kalkış noktasına yöneliniyor...")

    def set_target_altitude(self, alt):
        self.log_ekrani.append(
            f'<span style="color:#00b4d8;">[NAVİGASYON] Hedef irtifa {alt} metre olarak güncellendi.</span>'
        )

    def set_waypoint(self):
        if self.latest_aircraft_lat is None or self.latest_aircraft_lon is None:
            self.update_log("[NAVİGASYON] Waypoint kaydedilemedi: geçerli GPS yok.")
            return
        wp = {"lat": self.latest_aircraft_lat, "lon": self.latest_aircraft_lon}
        self.user_waypoints.append(wp)
        if len(self.user_waypoints) > config.USER_WAYPOINTS_MAX:
            self.user_waypoints = self.user_waypoints[-config.USER_WAYPOINTS_MAX :]
        self._publish_waypoints_to_map()
        self.update_log("[NAVİGASYON] Mevcut koordinat Waypoint olarak kaydedildi.")

    def draw_safe_zone(self):
        self.update_log("[SİSTEM] Coğrafi sınırlandırma (Geofence) alanı oluşturuluyor...")

    def refresh_tactical_scene(self):
        if self.map_view is None:
            return
        self._schedule_prediction_recompute(True)
        self.update_log("[HARİTA] Uçuş koridoru / yol ağı yeniden hesaplandı.")

    def set_tactical_scene(self, preset):
        if self.map_view is None:
            return
        p = str(preset or "patrol").strip().lower()
        if p not in ("patrol", "alert", "evasion"):
            p = "patrol"
        self._schedule_prediction_recompute(True)
        self.update_log(f"[HARİTA] Koridor yenileme ({p.upper()}).")

    def toggle_ai(self):
        self.ai_tracking_active = not self.ai_tracking_active
        self.thread.ai_enabled = self.ai_tracking_active
        if self.ai_tracking_active:
            self.btn_ai_tracking.setStyleSheet(self.ai_active_style)
            self.update_log("[TAKTiK] Yapay Zeka Hedef Tespiti Aktif")
        else:
            self.btn_ai_tracking.setStyleSheet(self.ai_default_style)
            self.update_log("[TAKTiK] Yapay Zeka Hedef Tespiti Pasif")

    def start_kamikaze(self):
        self.update_log("[KAMİKAZE] Dalış protokolü beklemede...")

    def send_gimbal_command(self, yaw_cmd, pitch_cmd):
        lim = config.GIMBAL_CMD_MAX
        yaw_cmd = int(max(-lim, min(lim, yaw_cmd)))
        pitch_cmd = int(max(-lim, min(lim, pitch_cmd)))
        if self.last_control_sent == (yaw_cmd, pitch_cmd):
            return
        packet = {"yaw": yaw_cmd, "pitch": pitch_cmd}
        try:
            self.control_socket.sendto(json.dumps(packet).encode("utf-8"), self.control_addr)
            self.last_control_sent = (yaw_cmd, pitch_cmd)
        except OSError:
            self.set_connection_status(False)

    def update_clock(self):
        self.clock_label.setText(QTime.currentTime().toString("HH:mm:ss"))
        cm = self.competition_manager
        if cm is not None:
            if cm.server_offset_ms is not None:
                self.server_time_offset_ms = int(cm.server_offset_ms)
            _rivals, rx_mono = cm.rivals()
            online = rx_mono is not None and (time.monotonic() - rx_mono) < 3.0
            if online != self.server_online:
                self.set_server_status(online)
        self.server_time_label.setText(f"Sunucu Saati: {self.get_server_time_display()}")

    def update_telemetry_ui(self, telemetry_payload):
        payload_with_qr = dict(telemetry_payload)
        if self.latest_qr_data:
            payload_with_qr["qr_data"] = self.latest_qr_data
            payload_with_qr["qr_payload"] = self.latest_qr_data
        self.thread.telemetry_data = payload_with_qr
        altitude = telemetry_payload.get("alt")
        airspeed = telemetry_payload.get("airspeed", telemetry_payload.get("speed"))
        heading = telemetry_payload.get("heading", telemetry_payload.get("yaw"))
        groundspeed = telemetry_payload.get("groundspeed", telemetry_payload.get("speed"))
        roll = telemetry_payload.get("roll")
        pitch = telemetry_payload.get("pitch")
        yaw = telemetry_payload.get("yaw")

        if altitude is not None:
            self.altitude_lcd.display(f"{altitude:.1f}")
        if airspeed is not None:
            self.airspeed_bar.setValue(max(0, min(config.AIRSPEED_BAR_MAX, int(airspeed))))
        if heading is not None:
            heading_int = int(heading) % 360
            self.heading_dial.setValue(heading_int)
            self.heading_lcd.display(heading_int)
        if roll is not None:
            self.dynamic_roll.setText(f"Roll: {roll:.1f}°")
        if pitch is not None:
            self.dynamic_pitch.setText(f"Pitch: {pitch:.1f}°")
        if yaw is not None:
            self.dynamic_yaw.setText(f"Yaw: {yaw:.1f}°")
        self.dynamic_gps.setText("GPS: 3D Fix")
        if groundspeed is not None:
            self.dynamic_range.setText(f"Menzil: {int(groundspeed * 10)}m")
        try:
            self.latest_aircraft_lat = float(
                self._first_number(telemetry_payload, "iha_enlem", "lat", "enlem")
            )
            self.latest_aircraft_lon = float(
                self._first_number(telemetry_payload, "iha_boylam", "lon", "boylam")
            )
            self.flight_track_history.append((self.latest_aircraft_lat, self.latest_aircraft_lon))
            if len(self.flight_track_history) > config.FLIGHT_TRACK_MAX_POINTS:
                self.flight_track_history = self.flight_track_history[
                    -config.FLIGHT_TRACK_MAX_POINTS :
                ]
        except (TypeError, ValueError):
            self.latest_aircraft_lat = None
            self.latest_aircraft_lon = None

        qr_data = payload_with_qr.get("qr_data", "").strip()
        self.qr_status_label.setText(f"QR: {qr_data}" if qr_data else "QR: Arama Devam Ediyor...")
        self._update_competition_snapshot(payload_with_qr)
        self._evaluate_hss_proximity()
        self._publish_telemetry_to_map()
        self._maybe_schedule_corridor_for_telemetry()

    def _get_active_flight_mode(self):
        for mode_button in self.flight_mode_buttons.buttons():
            if mode_button.isChecked():
                return mode_button.text()
        return ""

    def set_connection_status(self, is_connected):
        if is_connected:
            self.connection_indicator.setStyleSheet(
                "background-color: #00d084; border: 1px solid #4dffb8; border-radius: 6px;"
            )
            self._set_data_flow_alive(True)
        else:
            self.connection_indicator.setStyleSheet(
                "background-color: #d00000; border: 1px solid #ff6b6b; border-radius: 6px;"
            )
            self.dynamic_gps.setText("GPS: No Fix")
            self._set_data_flow_alive(False)

    def set_server_status(self, is_online):
        self.server_online = bool(is_online)
        if self.server_online:
            self.server_status_label.setText("SERVER: ONLINE")
            self.server_indicator.setStyleSheet(
                "background-color: #00d084; border: 1px solid #4dffb8; border-radius: 6px;"
            )
        else:
            self.server_status_label.setText("SERVER: OFFLINE")
            self.server_indicator.setStyleSheet(
                "background-color: #d00000; border: 1px solid #ff6b6b; border-radius: 6px;"
            )

    def set_server_time_epoch_ms(self, server_epoch_ms):
        now_ms = QDateTime.currentDateTimeUtc().toMSecsSinceEpoch()
        self.server_time_offset_ms = int(server_epoch_ms) - int(now_ms)

    def get_server_time_display(self):
        if self.server_time_offset_ms is None:
            return "--:--:--.---"
        now_ms = QDateTime.currentDateTimeUtc().toMSecsSinceEpoch()
        server_ms = now_ms + self.server_time_offset_ms
        return QDateTime.fromMSecsSinceEpoch(server_ms, Qt.UTC).toString("HH:mm:ss.zzz")

    def set_hss_zones(self, zones):
        raw_zones = list(zones or [])
        self.hss_zones = raw_zones
        if not raw_zones:
            self._set_hss_status_text("HSS Pasif")
            self._schedule_prediction_recompute(True)
            return
        self._set_hss_status_text("HSS Verileri Senkronize Ediliyor...")
        primary_id = None
        primary_radius = None
        for z in raw_zones:
            zid = z.get("id", "?")
            self.update_log(f"HSS ID: {zid} koordinatları haritaya işleniyor...")
            if primary_id is None:
                primary_id = zid
                primary_radius = z.get("hssYaricap")
        if primary_id is not None:
            self._set_hss_status_text(
                f"Tehdit Bölgesi ID:{primary_id} Tanımlandı - Yarıçap: {primary_radius}m"
            )
        self._schedule_prediction_recompute(False)
        self._evaluate_hss_proximity()

    def _set_hss_status_text(self, message, danger=False):
        self.hss_status_label.setText(f"HSS_STATUS: {message}")
        if danger:
            self.hss_status_label.setStyleSheet(
                "color: #ff4d4f; font-size: 12px; font-weight: 800;"
            )
        else:
            self.hss_status_label.setStyleSheet(
                "color: #8ecae6; font-size: 12px; font-weight: 700;"
            )

    def _set_hss_alarm_visual(self, active):
        if active:
            self.hss_status_label.setStyleSheet(
                "color: #ff1f1f; font-size: 12px; font-weight: 900;"
            )
            if self.map_view is not None:
                self.map_view.setStyleSheet("border: 2px solid #ff1f1f; border-radius: 8px;")
        else:
            if self.map_view is not None:
                self.map_view.setStyleSheet("")

    def _map_hss_zone_to_radar(self, zone):
        try:
            lat = float(zone.get("enlem"))
            lon = float(zone.get("boylam"))
            radius_m = float(zone.get("hssYaricap"))
        except (TypeError, ValueError):
            return None
        b = self.flight_area_bounds
        lat_span = max(1e-9, b["max_lat"] - b["min_lat"])
        lon_span = max(1e-9, b["max_lon"] - b["min_lon"])
        x_norm = ((lon - b["min_lon"]) / lon_span) * 2.0 - 1.0
        y_norm = ((lat - b["min_lat"]) / lat_span) * 2.0 - 1.0
        x_norm = max(-1.0, min(1.0, x_norm))
        y_norm = max(-1.0, min(1.0, y_norm))
        lat_mid = (b["min_lat"] + b["max_lat"]) * 0.5
        meters_per_deg_lat = 111_320.0
        meters_per_deg_lon = 111_320.0 * math.cos(math.radians(lat_mid))
        width_m = lon_span * meters_per_deg_lon
        height_m = lat_span * meters_per_deg_lat
        half_min_m = max(1.0, min(width_m, height_m) * 0.5)
        r_norm = max(0.005, min(1.0, radius_m / half_min_m))
        return {"x": x_norm, "y": y_norm, "r": r_norm}

    @staticmethod
    def _haversine_m(lat1, lon1, lat2, lon2):
        r = 6_371_000.0
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        d_phi = math.radians(lat2 - lat1)
        d_lam = math.radians(lon2 - lon1)
        a = (
            math.sin(d_phi * 0.5) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam * 0.5) ** 2
        )
        c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(1e-12, 1.0 - a)))
        return r * c

    def _evaluate_hss_proximity(self):
        if self.latest_aircraft_lat is None or self.latest_aircraft_lon is None:
            return
        if not self.hss_zones:
            self._set_hss_status_text("HSS Pasif")
            self.hss_threat_active = False
            self._set_hss_alarm_visual(False)
            return

        threat_zone_id = None
        for zone in self.hss_zones:
            try:
                zid = int(zone.get("id", 0))
                zlat = float(zone.get("enlem"))
                zlon = float(zone.get("boylam"))
                zrad = float(zone.get("hssYaricap"))
            except (TypeError, ValueError):
                continue
            dist_m = self._haversine_m(
                self.latest_aircraft_lat, self.latest_aircraft_lon, zlat, zlon
            )
            if dist_m <= (zrad + config.HSS_THREAT_MARGIN_M):
                threat_zone_id = zid
                break
        if threat_zone_id is not None:
            self.update_log("HSS Bölgesi Tespit Edildi: Güvenli rota yeniden hesaplanıyor...")
            if not self.hss_threat_active:
                self.update_log("HSS ALARMI: Otonom mod askıya alındı.")
                self._suspend_autonomous_mode()
            self.hss_threat_active = True
            self._set_hss_status_text(
                f"HSS ALARMI - Tehdit Bölgesi ID:{threat_zone_id}",
                danger=True,
            )
            self._set_hss_alarm_visual(True)
            return
        self.hss_threat_active = False
        self._set_hss_alarm_visual(False)
        self._set_hss_status_text("Güvenli Koridor Analiz Ediliyor...")

    def _suspend_autonomous_mode(self):
        safe_mode = "FBWA"
        mode_map = self.master.mode_mapping()
        safe_mode_id = mode_map.get(safe_mode.upper()) if mode_map else None
        if safe_mode_id is not None:
            self.master.set_mode(safe_mode_id)
            self.update_log("[UÇUŞ KONTROL] HSS güvenliği: FBWA moduna geçildi.")
        else:
            self.update_log(
                "[UÇUŞ KONTROL] HSS güvenliği: FBWA bulunamadı, manuel kontrol gerekli."
            )
        for mode_button in self.flight_mode_buttons.buttons():
            if mode_button.text().upper() == safe_mode:
                mode_button.setChecked(True)
                break

    def append_telemetry_success(self, message):
        self.telemetry_log.append(f'<span style="color:#00d084;">✔ {message}</span>')

    def handle_qr_data_update(self, qr_data):
        self.latest_qr_data = (qr_data or "").strip()
        self.thread.telemetry_data["qr_data"] = self.latest_qr_data
        self.thread.telemetry_data["qr_payload"] = self.latest_qr_data
        self.qr_status_label.setText(
            f"QR: {self.latest_qr_data}" if self.latest_qr_data else "QR: Arama Devam Ediyor..."
        )
        if self.latest_qr_data:
            self._append_qr_row(self.latest_qr_data, "Gönderildi")
            self._show_qr_toast(f"QR OKUNDU: {self.latest_qr_data}")

    def append_telemetry_log_entry(self, line, level, raw_message):
        level_upper = str(level).upper()
        msg_lower = str(raw_message).lower()
        color = "#ffffff"
        if "api post ok" in msg_lower or "http 200" in msg_lower or "başarı" in msg_lower:
            color = "#00d084"
        elif level_upper in ("ERROR", "CRITICAL"):
            color = "#ff4d4f"
        self.telemetry_log.append(f'<span style="color:{color};">{line}</span>')

    def _append_qr_row(self, payload, status):
        telemetry = self.thread.telemetry_data or {}
        lat = telemetry.get("lat", telemetry.get("enlem"))
        lon = telemetry.get("lon", telemetry.get("boylam"))
        if lat is None or lon is None:
            konum = "N/A"
        else:
            konum = f"{float(lat):.6f} / {float(lon):.6f}"
        timestamp = QTime.currentTime().toString("HH:mm:ss")
        row = self.qr_table.rowCount()
        self.qr_table.insertRow(row)
        row_values = [timestamp, payload, konum, status]
        for col_idx, value in enumerate(row_values):
            item = QTableWidgetItem(str(value))
            self.qr_table.setItem(row, col_idx, item)
        self._highlight_qr_row(row)

    def _highlight_qr_row(self, row):
        highlight = QColor("#0f5132")
        for col_idx in range(self.qr_table.columnCount()):
            item = self.qr_table.item(row, col_idx)
            if item is not None:
                item.setBackground(highlight)
        QTimer.singleShot(config.QR_ROW_HIGHLIGHT_MS, lambda r=row: self._clear_qr_row_highlight(r))

    def _clear_qr_row_highlight(self, row):
        if row >= self.qr_table.rowCount():
            return
        transparent = QColor(0, 0, 0, 0)
        for col_idx in range(self.qr_table.columnCount()):
            item = self.qr_table.item(row, col_idx)
            if item is not None:
                item.setBackground(transparent)

    def _show_qr_toast(self, text):
        self.qr_toast_label.setText(text)
        self.qr_toast_label.adjustSize()
        self._position_qr_toast()
        self.qr_toast_label.show()
        self.qr_toast_label.raise_()
        self.qr_toast_timer.start(config.QR_TOAST_MS)

    def _position_qr_toast(self):
        margin = 12
        x = max(margin, self.video_label.width() - self.qr_toast_label.width() - margin)
        y = margin
        self.qr_toast_label.move(x, y)

    @staticmethod
    def _first_number(payload, *keys):
        for key in keys:
            v = payload.get(key)
            if v is None:
                continue
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
        return None

    def _update_competition_snapshot(self, payload):
        """
        Doküman 7.1 alanlarını tercih eder (Unity ``iha_*`` gönderir). Eski ``speed`` alanı km/h
        olduğu için hız olarak kullanılmaz; ``iha_hiz`` / ``groundspeed`` m/s'dir.
        Açı normalizasyonu ve aralık kontrolü ``competition_protocol`` içinde yapılır.
        """
        if self.competition_manager is None:
            return
        num = self._first_number
        gps = payload.get("gps_saati") if isinstance(payload.get("gps_saati"), dict) else None
        try:
            self.competition_manager.update_telemetry_snapshot(
                enlem=num(payload, "iha_enlem", "lat", "enlem"),
                boylam=num(payload, "iha_boylam", "lon", "boylam"),
                irtifa=num(payload, "iha_irtifa", "alt", "irtifa"),
                dikilme=num(payload, "iha_dikilme", "pitch") or 0.0,
                yonelme=num(payload, "iha_yonelme", "heading", "yaw") or 0.0,
                yatis=num(payload, "iha_yatis", "roll") or 0.0,
                hiz=num(payload, "iha_hiz", "groundspeed") or 0.0,
                batarya=num(payload, "iha_batarya", "battery"),
                otonom=int(num(payload, "iha_otonom") or 0),
                gps_saati=gps,
            )
        except Exception as exc:
            logging.getLogger("AquilaGCS").error("Competition snapshot update failed: %s", exc)

    def handle_rivals_update(self, rivals):
        """Sunucudaki rakip İHA konumları → düşman tablosu + koridor hedefi (en yakın rakip)."""
        self.rivals = list(rivals or [])
        self.enemy_table.setRowCount(len(self.rivals))
        for row, rv in enumerate(self.rivals):
            values = [
                f"T{rv.takim_numarasi}",
                f"{rv.enlem:.6f}",
                f"{rv.boylam:.6f}",
                f"{rv.irtifa:.0f}m ({rv.zaman_farki_ms} ms)",
            ]
            for col_idx, value in enumerate(values):
                self.enemy_table.setItem(row, col_idx, QTableWidgetItem(value))

        nearest = None
        if self.latest_aircraft_lat is not None and self.latest_aircraft_lon is not None:
            best_d = None
            for rv in self.rivals:
                d = self._haversine_m(
                    self.latest_aircraft_lat, self.latest_aircraft_lon, rv.enlem, rv.boylam
                )
                if best_d is None or d < best_d:
                    best_d, nearest = d, rv
        if nearest is not None:
            self._path_target_lat = float(nearest.enlem)
            self._path_target_lon = float(nearest.boylam)
        else:
            self._path_target_lat = None
            self._path_target_lon = None
        self._schedule_prediction_recompute(False)

    def handle_detection_update(self, detection_payload):
        """
        Kamera tespiti yalnızca gimbal/yönelim komutunu besler. Rakip coğrafi konumu pikselden
        tahmin EDİLMEZ; konumlar yarışma sunucusundan gelir (``handle_rivals_update``).
        """
        if not self.ai_tracking_active or not detection_payload.get("detected"):
            self.send_gimbal_command(0, 0)
            return

        target_center = detection_payload.get("center")
        frame_size = detection_payload.get("frame_size", (1, 1))
        if not target_center:
            self.send_gimbal_command(0, 0)
            return

        frame_w = max(frame_size[0], 1)
        frame_h = max(frame_size[1], 1)
        center_x, center_y = target_center
        ex = (center_x - (frame_w / 2.0)) / (frame_w / 2.0)
        ey = (center_y - (frame_h / 2.0)) / (frame_h / 2.0)
        yaw_cmd = int(max(-100, min(100, ex * 80.0)))
        pitch_cmd = int(max(-100, min(100, -ey * 80.0)))
        self.send_gimbal_command(yaw_cmd, pitch_cmd)

    # İşçiden gelen yazıları Terminale basar
    def update_log(self, text):
        self.log_ekrani.append(text)
        logging.getLogger("AquilaGCS").info("%s", str(text))
        low = str(text).lower()
        if "api post ok" in low or "http 200" in low:
            self.set_server_status(True)
            self._set_data_flow_alive(True)
            self._data_flow_cut_logged = False
            self.append_telemetry_success(str(text))
        elif (
            "failed" in low or "http 401" in low or "http 400" in low or "sunucu bekleniyor" in low
        ):
            self.set_server_status(False)
            self._set_data_flow_alive(False)
            if "sunucu bekleniyor" in low and not self._data_flow_cut_logged:
                self.log_ekrani.append("VERİ AKIŞI KESİLDİ - SON KONUMDA BEKLENİYOR")
                self._data_flow_cut_logged = True

    def closeEvent(self, event):
        try:
            self._abort_guidance_mavlink(
                "Uygulama kapatılıyor — GUIDED koridor durduruldu.", voice=False
            )
        except Exception:
            pass
        try:
            if self.competition_manager is not None:
                self.competition_manager.shutdown()
        except Exception:
            pass
        try:
            sys.stdout = self._stdout_original
            sys.stderr = self._stderr_original
        except Exception:
            pass
        try:
            logging.getLogger().removeHandler(self.qt_log_handler)
        except Exception:
            pass
        try:
            self.control_socket.close()
        except OSError:
            pass
        super().closeEvent(event)


def _configure_webengine_local_security_early() -> None:
    """QApplication oluştuktan sonra, ilk QWebEngineView öncesi: file:// + HTTPS tile izinleri."""
    if not WEBENGINE_AVAILABLE or QWebEngineSettings is None:
        return
    try:
        from PySide6.QtWebEngineCore import QWebEngineProfile

        wa = QWebEngineSettings.WebAttribute
        st = QWebEngineProfile.defaultProfile().settings()
        st.setAttribute(wa.LocalContentCanAccessRemoteUrls, True)
        st.setAttribute(wa.LocalContentCanAccessFileUrls, True)
        logging.getLogger("AquilaGCS").info(
            "[HARITA] defaultProfile: LocalContentCanAccessRemoteUrls / LocalContentCanAccessFileUrls = True"
        )
    except Exception as exc:
        logging.getLogger("AquilaGCS").warning(
            "[HARITA] WebEngine varsayılan profil güvenlik ayarı uygulanamadı: %s", exc
        )


if __name__ == "__main__":
    setup_gcs_logging(os.getenv("AQUILA_LOG_LEVEL", "INFO"))
    app = QApplication(sys.argv)
    _configure_webengine_local_security_early()
    window = AquilaGCS()
    window.show()
    sys.exit(app.exec())
