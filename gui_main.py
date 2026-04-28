import sys
import math
import json
import socket
import time
import logging
import os
import numpy as np
import cv2
from ultralytics import YOLO
from pymavlink import mavutil
from PySide6.QtWidgets import QApplication, QMainWindow, QLabel, QTextEdit, QVBoxLayout, QHBoxLayout, QWidget, QPushButton, QProgressBar, QGroupBox, QLCDNumber, QFrame, QDial, QGridLayout, QScrollArea, QButtonGroup, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView
from PySide6.QtCore import QThread, Signal, Qt, QTimer, QTime, QDateTime, QObject
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor, QPen, QBrush, QFont

from CompetitionManager import CompetitionManager


class UiLogEmitter(QObject):
    log_signal = Signal(str, str, str)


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
        self.setMinimumHeight(220)

    def set_zones(self, zones):
        self._zones = zones or []
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#102030"))

        margin = 12
        radar_rect = self.rect().adjusted(margin, margin, -margin, -margin)
        cx, cy = radar_rect.center().x(), radar_rect.center().y()
        radius = min(radar_rect.width(), radar_rect.height()) * 0.45

        grid_pen = QPen(QColor("#2f4564"))
        grid_pen.setWidth(1)
        painter.setPen(grid_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(radar_rect.center(), int(radius), int(radius))
        painter.drawEllipse(radar_rect.center(), int(radius * 0.66), int(radius * 0.66))
        painter.drawEllipse(radar_rect.center(), int(radius * 0.33), int(radius * 0.33))
        painter.drawLine(int(cx - radius), int(cy), int(cx + radius), int(cy))
        painter.drawLine(int(cx), int(cy - radius), int(cx), int(cy + radius))

        for zone in self._zones:
            zx = float(zone.get("x", 0.0))
            zy = float(zone.get("y", 0.0))
            zr = float(zone.get("r", 0.04))
            px = cx + (max(-1.0, min(1.0, zx)) * radius)
            py = cy - (max(-1.0, min(1.0, zy)) * radius)
            pr = max(3.0, min(radius * 0.5, zr * radius))
            painter.setPen(QPen(QColor("#ff6b6b"), 1))
            painter.setBrush(QBrush(QColor(255, 0, 0, 80)))
            painter.drawEllipse(int(px - pr), int(py - pr), int(pr * 2), int(pr * 2))

        painter.setPen(QColor("#8ecae6"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
        painter.drawText(10, 20, "HSS RADAR")
        painter.drawText(10, self.height() - 10, f"Zones: {len(self._zones)}")

# --- ARKA PLAN İŞÇİSİ (KAMERA VE YOLO BURADA ÇALIŞACAK) ---
class VideoThread(QThread):
    change_pixmap_signal = Signal(QImage) # Ekrana görüntü basma sinyali
    log_signal = Signal(str)              # Terminale log basma sinyali
    detection_signal = Signal(object)     # Tespit verisini UI'a iletir
    qr_data_signal = Signal(str)          # QR verisini asenkron iletir

    def __init__(self):
        super().__init__()
        self.ai_enabled = False
        self.smoothed_target_center = None
        self.tracking_alpha = 0.25
        self.telemetry_data = {}
        self.qr_detector = cv2.QRCodeDetector()
        self.last_qr_data = ""

    def run(self):
        self.log_signal.emit("[SİSTEM] Video UDP alıcısı başlatılıyor (127.0.0.1:14550)...")
        video_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        video_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        video_sock.bind(("127.0.0.1", 14550))
        video_sock.settimeout(0.03)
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
            usable_w = max(1, w - 2 * margin_x)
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
                data, _addr = video_sock.recvfrom(65536)
                if data:
                    frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if frame is not None:
                        last_frame_time = time.monotonic()
            except socket.timeout:
                pass
            except OSError:
                break

            if frame is None:
                black_w, black_h = 800, 600
                frame = np.zeros((black_h, black_w, 3), dtype=np.uint8)
                if (time.monotonic() - last_frame_time) > 1.0:
                    cv2.putText(
                        frame,
                        "VIDEO DISCONNECTED (UDP 14550)",
                        (130, 290),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.7,
                        (0, 0, 255),
                        2,
                        cv2.LINE_AA,
                    )

            if frame is not None:
                qr_data, _points, _straight_qrcode = self.qr_detector.detectAndDecode(frame)
                qr_data = (qr_data or "").strip()
                if qr_data != self.last_qr_data:
                    self.last_qr_data = qr_data
                    self.qr_data_signal.emit(qr_data)

                target_detected = False
                target_center = None

                if self.ai_enabled:
                    results = model.predict(frame, conf=0.5, verbose=False)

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
                                offset_ratio = math.hypot(dx, dy) / max(1.0, math.hypot(frame_center[0], frame_center[1]))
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

                draw_fpv_osd(frame)

                # Görüntüyü AQUILA arayüz formatına çevir
                rgb_image = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                h, w, ch = rgb_image.shape
                bytes_per_line = ch * w
                convert_to_Qt_format = QImage(rgb_image.data, w, h, bytes_per_line, QImage.Format_RGB888)
                
                # Görüntüyü HUD ekranına sığacak şekilde pürüzsüz ölçekle
                p = convert_to_Qt_format.scaled(800, 600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.change_pixmap_signal.emit(p)
        video_sock.close()

class TelemetryThread(QThread):
    """Unity telemetrisini UDP 14552'den okur; arayüz donmaz."""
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
        sock.bind(("127.0.0.1", 14552))
        sock.settimeout(0.2)

        while True:
            try:
                data, _addr = sock.recvfrom(8192)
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
            except socket.timeout:
                if self.is_connected and (time.monotonic() - self.last_packet_ts) > 1.0:
                    self.is_connected = False
                    self.connection_signal.emit(False)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            except OSError:
                break
        sock.close()

# --- ANA ARAYÜZ (KOMUTA MERKEZİ VİTRİNİ) ---
class AquilaGCS(QMainWindow):
    def __init__(self):
        super().__init__()
        self.is_armed = False
        self.ai_tracking_active = False
        self.enemy_track_counter = 0
        self.enemy_tracks = {}
        self.server_online = False
        self.server_time_offset_ms = None
        self.last_control_sent = (None, None)
        self.latest_qr_data = ""
        self.competition_manager = None
        self._qr_highlight_rows = set()
        base_url = os.getenv("AQUILA_API_BASE_URL", "").strip()
        if base_url:
            try:
                self.competition_manager = CompetitionManager(base_url=base_url, log=self.update_log)
            except Exception as exc:
                logging.getLogger("AquilaGCS").error("CompetitionManager init failed: %s", exc)
        self.hss_zones = [
            {"x": -0.55, "y": 0.45, "r": 0.08},
            {"x": 0.30, "y": -0.25, "r": 0.06},
            {"x": 0.70, "y": 0.15, "r": 0.05},
        ]
        self.control_addr = ("127.0.0.1", 14551)
        self.control_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # MAVLink komut kanalı video portundan ayrıldı (14550 video için ayrıldı).
        self.master = mavutil.mavlink_connection("udpout:127.0.0.1:14553")
        self.master.target_system = 1
        self.master.target_component = 1
        
        # Pencere Ayarları
        self.setWindowTitle("AQUILA Tactical Suite - Ground Control Station")
        self.resize(1400, 820)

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
            logo_label.setPixmap(logo_pixmap.scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            logo_label.setText("AQ")
            logo_label.setAlignment(Qt.AlignCenter)
            logo_label.setFixedSize(28, 28)
            logo_label.setStyleSheet("background-color:#415a77; border-radius:8px; color:#e0e1dd; font-weight:bold;")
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
        self.qr_status_label = QLabel("QR: Arama Devam Ediyor...")
        self.qr_status_label.setObjectName("statusLabel")
        status_layout.addLayout(connection_layout)
        status_layout.addLayout(server_layout)
        status_layout.addWidget(self.clock_label, alignment=Qt.AlignRight)
        status_layout.addWidget(self.gps_status_label, alignment=Qt.AlignRight)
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
            mode_button.clicked.connect(lambda checked=False, btn=mode_button: self.set_flight_mode(btn.text()))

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
        self.airspeed_bar.setRange(0, 300)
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
        for dynamic_label in [self.dynamic_roll, self.dynamic_pitch, self.dynamic_yaw, self.dynamic_gps, self.dynamic_range]:
            dynamic_label.setObjectName("dynamicData")
            dynamic_data_layout.addWidget(dynamic_label)
        left_layout.addWidget(dynamic_data_group)
        self.btn_arm = QPushButton("ARM / DISARM")
        self.btn_arm.setObjectName("leftArmButton")
        self.arm_default_style = "background-color: #fca311; color: #102030; border: 1px solid #ffba42;"
        self.arm_armed_style = "background-color: #d00000; color: #ffffff; border: 1px solid #ff6b6b;"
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
        self.video_label.setStyleSheet("border: 1px solid #8ecae6; border-radius: 10px; background-color: #0d1b2a; color: #e0e1dd; font-size: 20px;")
        self.video_label.setMinimumSize(700, 500)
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
        self.server_time_label.setStyleSheet("color:#00d084; font-size:12px; font-weight:700; padding-left:6px;")
        visor_layout.addWidget(self.server_time_label, alignment=Qt.AlignLeft)

        map_tab = QWidget()
        map_layout = QVBoxLayout(map_tab)
        map_layout.setContentsMargins(6, 6, 6, 6)
        self.hss_radar = HssRadarWidget()
        self.hss_radar.set_zones(self.hss_zones)
        map_layout.addWidget(self.hss_radar)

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
            altitude_button.clicked.connect(lambda checked=False, alt=altitude_text: self.set_target_altitude(alt.replace("m", "")))
            nav_altitude_layout.addWidget(altitude_button)
        default_altitude = self.altitude_buttons.buttons()[1]
        default_altitude.setChecked(True)
        nav_layout.addLayout(nav_altitude_layout)
        self.btn_set_wp = QPushButton("Hedefe Git (Set WP)")
        self.btn_safe_zone = QPushButton("Güvenli Alan Çiz")
        self.btn_set_wp.clicked.connect(self.set_waypoint)
        self.btn_safe_zone.clicked.connect(self.draw_safe_zone)
        nav_layout.addWidget(self.btn_set_wp)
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
        self.qr_table.setHorizontalHeaderLabels(["Zaman Damgası", "Payload (Veri)", "İHA Konumu (Lat/Lon)", "Durum"])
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
        
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(100)
        self.update_clock()

        self.set_connection_status(False)
        self._setup_log_routing()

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

    # İşçiden gelen görüntüyü ekrana basar
    def update_image(self, qt_img):
        self.video_label.setPixmap(QPixmap.fromImage(qt_img))
        self._position_qr_toast()

    def toggle_arm(self):
        self.is_armed = not self.is_armed
        self.master.mav.command_long_send(
            self.master.target_system,
            self.master.target_component,
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0,
            (1 if self.is_armed else 0),
            0,
            0,
            0,
            0,
            0,
            0,
        )
        if self.is_armed:
            self.btn_arm.setText("DISARM")
            self.btn_arm.setStyleSheet("background-color: #8b0000; color: #ffffff; border: 1px solid #ff6b6b;")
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

    def command_takeoff(self):
        self.update_log("[GÖREV] Otonom Kalkış (TAKE OFF) komutu gönderildi...")

    def command_land(self):
        self.update_log("[GÖREV] İniş (LAND) prosedürü devrede...")

    def command_rtl(self):
        self.update_log("[GÖREV] RTL (Eve Dönüş) aktif. İlk kalkış noktasına yöneliniyor...")

    def set_target_altitude(self, alt):
        self.log_ekrani.append(f'<span style="color:#00b4d8;">[NAVİGASYON] Hedef irtifa {alt} metre olarak güncellendi.</span>')

    def set_waypoint(self):
        self.update_log("[NAVİGASYON] Mevcut koordinat Waypoint olarak kaydedildi.")

    def draw_safe_zone(self):
        self.update_log("[SİSTEM] Coğrafi sınırlandırma (Geofence) alanı oluşturuluyor...")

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
        yaw_cmd = int(max(-100, min(100, yaw_cmd)))
        pitch_cmd = int(max(-100, min(100, pitch_cmd)))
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
            self.airspeed_bar.setValue(max(0, min(300, int(airspeed))))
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

        qr_data = payload_with_qr.get("qr_data", "").strip()
        self.qr_status_label.setText(
            f"QR: {qr_data}" if qr_data else "QR: Arama Devam Ediyor..."
        )
        self._update_competition_snapshot(payload_with_qr)

    def set_connection_status(self, is_connected):
        if is_connected:
            self.connection_indicator.setStyleSheet("background-color: #00d084; border: 1px solid #4dffb8; border-radius: 6px;")
        else:
            self.connection_indicator.setStyleSheet("background-color: #d00000; border: 1px solid #ff6b6b; border-radius: 6px;")
            self.dynamic_gps.setText("GPS: No Fix")

    def set_server_status(self, is_online):
        self.server_online = bool(is_online)
        if self.server_online:
            self.server_status_label.setText("SERVER: ONLINE")
            self.server_indicator.setStyleSheet("background-color: #00d084; border: 1px solid #4dffb8; border-radius: 6px;")
        else:
            self.server_status_label.setText("SERVER: OFFLINE")
            self.server_indicator.setStyleSheet("background-color: #d00000; border: 1px solid #ff6b6b; border-radius: 6px;")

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
        self.hss_zones = list(zones or [])
        self.hss_radar.set_zones(self.hss_zones)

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
        QTimer.singleShot(1800, lambda r=row: self._clear_qr_row_highlight(r))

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
        self.qr_toast_timer.start(2200)

    def _position_qr_toast(self):
        margin = 12
        x = max(margin, self.video_label.width() - self.qr_toast_label.width() - margin)
        y = margin
        self.qr_toast_label.move(x, y)

    def _update_competition_snapshot(self, payload):
        if self.competition_manager is None:
            return
        try:
            self.competition_manager.update_telemetry_snapshot(
                enlem=float(payload.get("lat", payload.get("enlem", 0.0)) or 0.0),
                boylam=float(payload.get("lon", payload.get("boylam", 0.0)) or 0.0),
                irtifa=float(payload.get("alt", payload.get("irtifa", 0.0)) or 0.0),
                dikilme=float(payload.get("pitch", 0.0) or 0.0),
                yonelme=float(payload.get("yaw", payload.get("heading", 0.0)) or 0.0),
                yatis=float(payload.get("roll", 0.0) or 0.0),
                hiz=float(payload.get("speed", payload.get("airspeed", 0.0)) or 0.0),
                batarya=float(payload.get("battery", 100.0) or 100.0),
                kilitlenme=int(payload.get("locked", 0) or 0),
                qr_payload=(payload.get("qr_payload", "") or "").strip(),
            )
        except Exception as exc:
            logging.getLogger("AquilaGCS").error("Competition snapshot update failed: %s", exc)

    def handle_detection_update(self, detection_payload):
        if not self.ai_tracking_active:
            self.enemy_tracks.clear()
            self.enemy_table.setRowCount(0)
            self.send_gimbal_command(0, 0)
            return
        if not detection_payload.get("detected"):
            self.enemy_tracks.clear()
            self.enemy_table.setRowCount(0)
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
        lat = 41.0000 + (center_y / frame_h) * 0.0250
        lon = 29.0000 + (center_x / frame_w) * 0.0250
        altitude = 850 + int((1.0 - center_y / frame_h) * 900)

        if "primary" not in self.enemy_tracks:
            self.enemy_track_counter += 1
            self.enemy_tracks["primary"] = f"ENM-{self.enemy_track_counter:02d}"
        enemy_id = self.enemy_tracks["primary"]

        self.enemy_table.setRowCount(1)
        row_values = [enemy_id, f"{lat:.5f}", f"{lon:.5f}", f"{altitude}m"]
        for col_idx, value in enumerate(row_values):
            self.enemy_table.setItem(0, col_idx, QTableWidgetItem(value))

    # İşçiden gelen yazıları Terminale basar
    def update_log(self, text):
        self.log_ekrani.append(text)
        logging.getLogger("AquilaGCS").info("%s", str(text))
        low = str(text).lower()
        if "api post ok" in low or "http 200" in low:
            self.set_server_status(True)
            self.append_telemetry_success(str(text))
        elif "failed" in low or "http 401" in low or "http 400" in low:
            self.set_server_status(False)

    def closeEvent(self, event):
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

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = AquilaGCS()
    window.show()
    sys.exit(app.exec())