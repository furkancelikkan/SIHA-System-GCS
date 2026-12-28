import json
import logging
import os
import sys
import time
from pathlib import Path

from pymavlink import mavutil
from PySide6.QtCore import QDateTime, QEvent, Qt, QTime, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView

    WEBENGINE_AVAILABLE = True
except ImportError:
    QWebEngineView = None
    QWebEngineSettings = None
    WEBENGINE_AVAILABLE = False

import config
from actuator_interface import ActuatorInterface, ControlCommand
from CompetitionManager import CompetitionManager
from gcs import theme
from gcs.log_bridge import QtLogHandler, StreamToLogger, UiLogEmitter
from gcs.map_bridge import MapBridge
from gcs.styles import (
    AI_ACTIVE_STYLE,
    AI_DEFAULT_STYLE,
    ARM_ARMED_STYLE,
    ARM_DEFAULT_STYLE,
    GCS_STYLESHEET,
    HSS_DANGER_STYLE,
    HSS_NORMAL_STYLE,
    LINK_DOWN_STYLE,
    LINK_OK_STYLE,
    LOG_ERROR,
    LOG_INFO,
    LOG_NAV,
    LOG_OK,
    MAP_ALARM_STYLE,
    QR_ROW_HIGHLIGHT,
)
from gcs.widgets import (
    CompassWidget,
    HoldButton,
    SectionCard,
    ValueReadout,
    kv_row,
    mini_readout,
)
from gcs.workers import TelemetryThread, VideoThread
from geo_utils import (
    first_number,
    haversine_m,
    hss_threat_zone_id,
    hss_zone_to_normalized,
    latlon_in_bounds,
    nearest_point,
    polyline_in_bounds,
    trim_polyline_start,
)
from hss_corridor_pathfinding import compute_hss_corridor_overlay
from logger import setup_gcs_logging
from mavlink_payloads import command_long_arm_disarm_send, set_position_target_global_int_send
from target_tracking import TrackResult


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
        self.latest_track: TrackResult | None = None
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
        # Gimbal / Unity kontrol komutları — main.py ile aynı katman (AQUILA_ACTUATOR_DRY_RUN=1 → gönderme)
        self.actuator = ActuatorInterface(
            logging.getLogger("AquilaGCS"), dry_run=config.ACTUATOR_DRY_RUN
        )
        self.master = mavutil.mavlink_connection(config.mavlink_out_connection())
        self.master.target_system = config.MAVLINK_TARGET_SYSTEM
        self.master.target_component = config.MAVLINK_TARGET_COMPONENT

        # Pencere Ayarları
        self.setWindowTitle("AQUILA Tactical Suite - Ground Control Station")
        self.resize(config.GCS_WINDOW_WIDTH, config.GCS_WINDOW_HEIGHT)

        self.setStyleSheet(GCS_STYLESHEET)
        self.setFont(theme.ui_font(13))

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(10)

        # --- TOP BAR (single row): brand | link | mode | GPS | battery | clocks ---
        header = QFrame()
        header.setObjectName("headerBar")
        header.setFixedHeight(56)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 8, 16, 8)
        header_layout.setSpacing(16)

        logo_label = QLabel()
        logo_pixmap = QPixmap(
            str(Path(__file__).resolve().parent / "resources" / "logo_aquila.jpeg")
        )
        if not logo_pixmap.isNull():
            logo_label.setPixmap(
                logo_pixmap.scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        else:
            logo_label.setText("AQ")
            logo_label.setAlignment(Qt.AlignCenter)
        logo_label.setFixedSize(32, 32)
        header_layout.addWidget(logo_label)
        title_layout = QVBoxLayout()
        title_layout.setSpacing(0)
        title_main = QLabel("AQUILA")
        title_main.setObjectName("titleMain")
        title_sub = QLabel("Ground Control Station")
        title_sub.setObjectName("titleSub")
        title_layout.addWidget(title_main)
        title_layout.addWidget(title_sub)
        header_layout.addLayout(title_layout)

        def header_sep() -> QFrame:
            sep = QFrame()
            sep.setObjectName("headerSep")
            sep.setFixedHeight(28)
            return sep

        header_layout.addWidget(header_sep())
        link_badge = QFrame()
        link_badge.setObjectName("linkBadge")
        link_layout = QHBoxLayout(link_badge)
        link_layout.setContentsMargins(10, 5, 12, 5)
        link_layout.setSpacing(8)
        self.connection_indicator = QLabel()
        self.connection_indicator.setObjectName("connectionIndicator")
        self.connection_indicator.setFixedSize(8, 8)
        self.connection_text_label = QLabel("NO LINK")
        self.connection_text_label.setObjectName("connectionText")
        link_layout.addWidget(self.connection_indicator, 0, Qt.AlignVCenter)
        link_layout.addWidget(self.connection_text_label, 0, Qt.AlignVCenter)
        header_layout.addWidget(link_badge)

        def header_item(caption: str, value_label: QLabel) -> None:
            box = QHBoxLayout()
            box.setSpacing(8)
            cap = QLabel(caption)
            cap.setObjectName("headerCaption")
            value_label.setObjectName("headerValue")
            box.addWidget(cap, 0, Qt.AlignVCenter)
            box.addWidget(value_label, 0, Qt.AlignVCenter)
            header_layout.addLayout(box)

        self.header_mode_label = QLabel("FBWA")
        self.gps_status_label = QLabel("NO FIX")
        self.header_battery_label = QLabel("--")
        header_item("MODE", self.header_mode_label)
        header_item("GPS", self.gps_status_label)
        header_item("BATTERY", self.header_battery_label)
        header_layout.addStretch()

        clock_box = QVBoxLayout()
        clock_box.setSpacing(0)
        self.clock_label = QLabel("00:00:00")
        self.clock_label.setObjectName("clockLabel")
        self.server_time_label = QLabel("Server --:--:--.---")
        self.server_time_label.setObjectName("serverClock")
        clock_box.addWidget(self.clock_label, alignment=Qt.AlignRight)
        clock_box.addWidget(self.server_time_label, alignment=Qt.AlignRight)
        header_layout.addLayout(clock_box)
        root_layout.addWidget(header)

        main_layout = QHBoxLayout()
        main_layout.setSpacing(10)
        root_layout.addLayout(main_layout, stretch=1)

        # --- LEFT: flight mode, flight data, attitude, heading, arm ---
        left_column = QWidget()
        left_column.setFixedWidth(312)
        left_layout = QVBoxLayout(left_column)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        modes_card = SectionCard("Flight mode")
        modes_track = QFrame()
        modes_track.setObjectName("segTrack")
        modes_row = QHBoxLayout(modes_track)
        modes_row.setContentsMargins(3, 3, 3, 3)
        modes_row.setSpacing(2)
        self.flight_mode_buttons = QButtonGroup(self)
        self.flight_mode_buttons.setExclusive(True)
        for mode_name in ["FBWA", "AUTO", "GUIDED", "MANUAL"]:
            mode_button = QPushButton(mode_name)
            mode_button.setObjectName("modeButton")
            mode_button.setCheckable(True)
            self.flight_mode_buttons.addButton(mode_button)
            modes_row.addWidget(mode_button)
        self.flight_mode_buttons.buttons()[0].setChecked(True)
        for mode_button in self.flight_mode_buttons.buttons():
            mode_button.clicked.connect(
                lambda checked=False, btn=mode_button: self.set_flight_mode(btn.text())
            )
            mode_button.clicked.connect(lambda checked=False: self._refresh_header_mode())
        modes_card.body.addWidget(modes_track)
        left_layout.addWidget(modes_card)

        data_card = SectionCard("Flight data")
        data_grid = QGridLayout()
        data_grid.setSpacing(8)
        self.altitude_lcd = ValueReadout("Altitude", "m")
        self.airspeed_bar = ValueReadout("Airspeed", "m/s")
        self.airspeed_bar.setRange(0, config.AIRSPEED_BAR_MAX)
        self.heading_lcd = ValueReadout("Heading", "deg")
        self.battery_readout = ValueReadout("Battery", "%")
        data_grid.addWidget(self.altitude_lcd, 0, 0)
        data_grid.addWidget(self.airspeed_bar, 0, 1)
        data_grid.addWidget(self.heading_lcd, 1, 0)
        data_grid.addWidget(self.battery_readout, 1, 1)
        data_card.body.addLayout(data_grid)
        self.battery_bar = QProgressBar()
        self.battery_bar.setRange(0, 100)
        self.battery_bar.setValue(0)
        self.battery_bar.setTextVisible(False)
        data_card.body.addWidget(self.battery_bar)
        left_layout.addWidget(data_card)

        attitude_card = SectionCard("Attitude")
        attitude_row = QHBoxLayout()
        attitude_row.setSpacing(8)
        self.dynamic_roll = QLabel("--")
        self.dynamic_pitch = QLabel("--")
        self.dynamic_yaw = QLabel("--")
        for caption, value_label in (
            ("Roll", self.dynamic_roll),
            ("Pitch", self.dynamic_pitch),
            ("Yaw", self.dynamic_yaw),
        ):
            attitude_row.addWidget(mini_readout(caption, value_label))
        attitude_card.body.addLayout(attitude_row)
        left_layout.addWidget(attitude_card)

        heading_card = SectionCard("Heading")
        self.heading_dial = CompassWidget()
        self.heading_dial.setRange(0, 359)
        self.heading_dial.setValue(0)
        self.heading_dial.setNotchesVisible(True)
        heading_card.body.addWidget(self.heading_dial, stretch=1)
        left_layout.addWidget(heading_card, stretch=1)

        # Written by the telemetry code; GPS state is shown in the top bar instead.
        self.dynamic_gps = QLabel("No fix", left_column)
        self.dynamic_gps.hide()
        self.dynamic_range = QLabel("--", left_column)
        self.dynamic_range.hide()

        arm_card = SectionCard("Vehicle")
        self.arm_state_label = QLabel("DISARMED")
        self.arm_state_label.setObjectName("armState")
        arm_hint = QLabel("Hold the button for 1.2 s to confirm")
        arm_hint.setObjectName("armHint")
        self.btn_arm = HoldButton("HOLD TO ARM", hold_ms=1200)
        self.btn_arm.setObjectName("armButton")
        self.arm_default_style = ARM_DEFAULT_STYLE
        self.arm_armed_style = ARM_ARMED_STYLE
        self.btn_arm.setStyleSheet(self.arm_default_style)
        self.btn_arm.confirmed.connect(self.toggle_arm)
        arm_head = QHBoxLayout()
        arm_head.addWidget(self.arm_state_label)
        arm_head.addStretch()
        arm_head.addWidget(arm_hint)
        arm_card.body.addLayout(arm_head)
        arm_card.body.addWidget(self.btn_arm)
        left_layout.addWidget(arm_card)
        main_layout.addWidget(left_column)

        # --- CENTRE: live video / map / log ---
        self.center_tabs = QTabWidget()
        visor_tab = QWidget()
        visor_layout = QVBoxLayout(visor_tab)
        visor_layout.setContentsMargins(8, 8, 8, 8)
        self.video_label = QLabel("No video")
        self.video_label.setObjectName("videoView")
        self.video_label.setAlignment(Qt.AlignCenter)
        self.video_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.video_label.setMinimumSize(config.VIDEO_LABEL_MIN_WIDTH, config.VIDEO_LABEL_MIN_HEIGHT)
        visor_layout.addWidget(self.video_label)
        self.qr_toast_label = QLabel("", self.video_label)
        self.qr_toast_label.setObjectName("qrToast")
        self.qr_toast_label.hide()
        self.qr_toast_timer = QTimer(self)
        self.qr_toast_timer.setSingleShot(True)
        self.qr_toast_timer.timeout.connect(self.qr_toast_label.hide)

        map_tab = QWidget()
        map_layout = QVBoxLayout(map_tab)
        map_layout.setContentsMargins(8, 8, 8, 8)
        if WEBENGINE_AVAILABLE:
            self.map_view = QWebEngineView()
            map_layout.addWidget(self.map_view)
            self._setup_leaflet_map()
        else:
            self.map_view = None
            webengine_warning = QLabel("Qt WebEngine is not available, map view disabled.")
            webengine_warning.setAlignment(Qt.AlignCenter)
            map_layout.addWidget(webengine_warning)

        self.log_ekrani = QTextEdit()
        self.log_ekrani.setReadOnly(True)
        self.log_ekrani.setPlaceholderText("No events yet")
        self.telemetry_log = QTextEdit()
        self.telemetry_log.setObjectName("telemetryLogView")
        self.telemetry_log.setReadOnly(True)
        self.telemetry_log.setPlaceholderText("No telemetry uploads yet")
        self.qr_table = QTableWidget(0, 4)
        self.qr_table.setHorizontalHeaderLabels(["TIME", "PAYLOAD", "UAV POSITION", "STATUS"])
        self.qr_table.verticalHeader().setVisible(False)
        self.qr_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.qr_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.qr_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.qr_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.qr_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.qr_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.qr_table.setShowGrid(False)

        def titled(title: str, widget: QWidget) -> QWidget:
            box = QWidget()
            lay = QVBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)
            cap = QLabel(title.upper())
            cap.setObjectName("cardTitle")
            lay.addWidget(cap)
            lay.addWidget(widget)
            return box

        log_tab = QWidget()
        log_layout = QHBoxLayout(log_tab)
        log_layout.setContentsMargins(12, 12, 12, 12)
        log_split = QSplitter(Qt.Horizontal)
        log_split.addWidget(titled("Events", self.log_ekrani))
        side_split = QSplitter(Qt.Vertical)
        side_split.addWidget(titled("Telemetry uplink", self.telemetry_log))
        side_split.addWidget(titled("QR detections", self.qr_table))
        log_split.addWidget(side_split)
        log_split.setSizes([600, 500])
        log_layout.addWidget(log_split)
        self.right_tabs = QTabWidget()  # kept for compatibility; logs now live in the Log tab

        self.center_tabs.addTab(visor_tab, "Live video")
        self.center_tabs.addTab(map_tab, "Map")
        self.center_tabs.addTab(log_tab, "Log")
        main_layout.addWidget(self.center_tabs, stretch=1)

        # --- RIGHT: navigation, mission, payload, competition ---
        right_column = QWidget()
        right_column.setFixedWidth(336)
        right_layout = QVBoxLayout(right_column)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        nav_card = SectionCard("Navigation")
        alt_track = QFrame()
        alt_track.setObjectName("segTrack")
        nav_altitude_layout = QHBoxLayout(alt_track)
        nav_altitude_layout.setContentsMargins(3, 3, 3, 3)
        nav_altitude_layout.setSpacing(2)
        self.altitude_buttons = QButtonGroup(self)
        self.altitude_buttons.setExclusive(True)
        for altitude_text in ["30m", "50m", "70m", "100m"]:
            altitude_button = QPushButton(altitude_text)
            altitude_button.setObjectName("altitudeButton")
            altitude_button.setCheckable(True)
            self.altitude_buttons.addButton(altitude_button)
            altitude_button.clicked.connect(
                lambda checked=False, alt=altitude_text: self.set_target_altitude(
                    alt.replace("m", "")
                )
            )
            nav_altitude_layout.addWidget(altitude_button)
        self.altitude_buttons.buttons()[1].setChecked(True)
        alt_caption = QLabel("Target altitude")
        alt_caption.setObjectName("kvCaption")
        nav_card.body.addWidget(alt_caption)
        nav_card.body.addWidget(alt_track)
        self.btn_set_wp = QPushButton("Mark waypoint")
        self.btn_guided_corridor = QPushButton("Fly HSS-free corridor")
        self.btn_guided_corridor.setObjectName("accentButton")
        self.btn_safe_zone = QPushButton("Geofence")
        self.btn_set_wp.clicked.connect(self.set_waypoint)
        self.btn_guided_corridor.clicked.connect(self.push_corridor_route_guided)
        self.btn_safe_zone.clicked.connect(self.draw_safe_zone)
        nav_card.body.addWidget(self.btn_guided_corridor)
        nav_row = QHBoxLayout()
        nav_row.setSpacing(8)
        nav_row.addWidget(self.btn_set_wp)
        nav_row.addWidget(self.btn_safe_zone)
        nav_card.body.addLayout(nav_row)
        right_layout.addWidget(nav_card)

        mission_card = SectionCard("Mission")
        mission_grid = QGridLayout()
        mission_grid.setSpacing(8)
        self.btn_takeoff = QPushButton("Take off")
        self.btn_land = QPushButton("Land")
        self.btn_rtl = QPushButton("Return home")
        self.btn_auto_pilot = QPushButton("Autopilot")
        for idx, btn in enumerate(
            (self.btn_takeoff, self.btn_land, self.btn_rtl, self.btn_auto_pilot)
        ):
            mission_grid.addWidget(btn, idx // 2, idx % 2)
        mission_card.body.addLayout(mission_grid)
        right_layout.addWidget(mission_card)

        payload_card = SectionCard("Target & payload")
        self.btn_ai_tracking = QPushButton("AI target tracking")
        self.ai_default_style = AI_DEFAULT_STYLE
        self.ai_active_style = AI_ACTIVE_STYLE
        self.btn_ai_tracking.setStyleSheet(self.ai_default_style)
        self.btn_follow = QPushButton("Follow me")
        track_row = QHBoxLayout()
        track_row.setSpacing(8)
        track_row.addWidget(self.btn_ai_tracking, stretch=3)
        track_row.addWidget(self.btn_follow, stretch=2)
        payload_card.body.addLayout(track_row)
        self.btn_kamikaze = QPushButton("Kamikaze")
        self.btn_kamikaze.setObjectName("dangerButton")
        self.btn_missile = QPushButton("Engage")
        self.btn_missile.setObjectName("dangerButton")
        danger_row = QHBoxLayout()
        danger_row.setSpacing(8)
        danger_row.addWidget(self.btn_kamikaze)
        danger_row.addWidget(self.btn_missile)
        payload_card.body.addLayout(danger_row)
        scene_track = QFrame()
        scene_track.setObjectName("segTrack")
        scene_row = QHBoxLayout(scene_track)
        scene_row.setContentsMargins(3, 3, 3, 3)
        scene_row.setSpacing(2)
        self.btn_scene_patrol = QPushButton("Patrol")
        self.btn_scene_alert = QPushButton("Alert")
        self.btn_scene_evasion = QPushButton("Evasion")
        self.btn_scene_refresh = QPushButton("Refresh")
        self.btn_scene_refresh.setToolTip("Recompute the corridor")
        for btn in (
            self.btn_scene_patrol,
            self.btn_scene_alert,
            self.btn_scene_evasion,
            self.btn_scene_refresh,
        ):
            btn.setObjectName("segButton")
            scene_row.addWidget(btn)
        scene_caption = QLabel("Corridor profile")
        scene_caption.setObjectName("kvCaption")
        payload_card.body.addWidget(scene_caption)
        payload_card.body.addWidget(scene_track)
        right_layout.addWidget(payload_card)

        comp_card = SectionCard("Competition server")
        self.server_indicator = QLabel()
        self.server_indicator.setObjectName("serverIndicator")
        self.server_indicator.setFixedSize(8, 8)
        self.server_status_label = QLabel("OFFLINE")
        self.server_status_label.setObjectName("serverStatusLabel")
        server_value = QWidget()
        server_value.setObjectName("kvRow")
        server_value_layout = QHBoxLayout(server_value)
        server_value_layout.setContentsMargins(0, 0, 0, 0)
        server_value_layout.setSpacing(6)
        server_value_layout.addWidget(self.server_indicator, 0, Qt.AlignVCenter)
        server_value_layout.addWidget(self.server_status_label, 0, Qt.AlignVCenter)
        server_row = QHBoxLayout()
        server_caption = QLabel("Server")
        server_caption.setObjectName("kvCaption")
        server_row.addWidget(server_caption)
        server_row.addStretch()
        server_row.addWidget(server_value)
        comp_card.body.addLayout(server_row)
        self.hss_status_label = QLabel("Idle")
        self.hss_status_label.setObjectName("hssStatusLabel")
        self.qr_status_label = QLabel("Searching")
        self.qr_status_label.setObjectName("statusLabel")
        for caption, value_label in (
            ("No-fly zones (HSS)", self.hss_status_label),
            ("Last QR", self.qr_status_label),
        ):
            row = kv_row(caption, value_label)
            value_label.setObjectName("kvValue")
            value_label.setMaximumWidth(170)
            comp_card.body.addWidget(row)
        self.enemy_table = QTableWidget(0, 4)
        self.enemy_table.setObjectName("enemyTable")
        self.enemy_table.setHorizontalHeaderLabels(["RIVAL", "LAT", "LON", "ALT"])
        self.enemy_table.verticalHeader().setVisible(False)
        self.enemy_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.enemy_table.setAlternatingRowColors(True)
        self.enemy_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.enemy_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.enemy_table.setShowGrid(False)
        comp_card.body.addWidget(self.enemy_table, stretch=1)
        self.enemy_placeholder = QLabel("No rival positions received yet", self.enemy_table)
        self.enemy_placeholder.setObjectName("tablePlaceholder")
        self.enemy_placeholder.setAlignment(Qt.AlignCenter)
        self.enemy_table.viewport().installEventFilter(self)
        right_layout.addWidget(comp_card, stretch=1)
        main_layout.addWidget(right_column)

        # --- SİSTEMİ ATEŞLE ---
        self.video_thread = VideoThread()
        self.video_thread.ai_enabled = self.ai_tracking_active
        self.video_thread.change_pixmap_signal.connect(self.update_image)
        self.video_thread.log_signal.connect(self.update_log)
        self.video_thread.track_signal.connect(self.handle_track_update)
        self.video_thread.lock_completed_signal.connect(self._on_lock_completed)
        self.video_thread.qr_data_signal.connect(self.handle_qr_data_update)
        self.video_thread.start()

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
            moved = haversine_m(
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
        pixmap = QPixmap.fromImage(qt_img)
        target = self.video_label.size()
        if target.width() > 1 and target.height() > 1:
            pixmap = pixmap.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.video_label.setPixmap(pixmap)
        self._position_qr_toast()

    def toggle_arm(self):
        self.is_armed = not self.is_armed
        command_long_arm_disarm_send(self.master, self.is_armed)
        if self.is_armed:
            self.btn_arm.setText("HOLD TO DISARM")
            self.btn_arm.setStyleSheet(self.arm_armed_style)
            self.arm_state_label.setText("ARMED")
            self.arm_state_label.setStyleSheet(HSS_DANGER_STYLE)
            self.update_log("[SİSTEM] UYARI: UÇAK SİLAHLANDIRILDI (ARMED)!")
        else:
            self.btn_arm.setText("HOLD TO ARM")
            self.btn_arm.setStyleSheet(self.arm_default_style)
            self.arm_state_label.setText("DISARMED")
            self.arm_state_label.setStyleSheet("")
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
        return latlon_in_bounds(lat, lon, self.flight_area_bounds)

    def _polyline_in_kutsal_sinir(self, points):
        return polyline_in_bounds(points, self.flight_area_bounds)

    def _current_guidance_alt_m(self):
        td = getattr(self.video_thread, "telemetry_data", None) or {}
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
        return trim_polyline_start(
            poly,
            self.latest_aircraft_lat,
            self.latest_aircraft_lon,
            config.GUIDED_TRIM_START_RADIUS_M,
        )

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
        dist = haversine_m(self.latest_aircraft_lat, self.latest_aircraft_lon, tgt[0], tgt[1])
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
            f'<span style="color:{LOG_NAV};">[NAVİGASYON] Hedef irtifa {alt} metre olarak güncellendi.</span>'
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
        self.video_thread.ai_enabled = self.ai_tracking_active
        if self.ai_tracking_active:
            self.btn_ai_tracking.setStyleSheet(self.ai_active_style)
            self.update_log("[TAKTiK] Yapay Zeka Hedef Tespiti Aktif")
        else:
            self.btn_ai_tracking.setStyleSheet(self.ai_default_style)
            self.update_log("[TAKTiK] Yapay Zeka Hedef Tespiti Pasif")

    def start_kamikaze(self):
        self.update_log("[KAMİKAZE] Dalış protokolü beklemede...")

    def send_gimbal_command(self, yaw_cmd, pitch_cmd):
        self.actuator.send(ControlCommand(yaw_cmd=int(yaw_cmd), pitch_cmd=int(pitch_cmd)))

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
        self.server_time_label.setText(f"Server {self.get_server_time_display()}")

    def update_telemetry_ui(self, telemetry_payload):
        payload_with_qr = dict(telemetry_payload)
        if self.latest_qr_data:
            payload_with_qr["qr_data"] = self.latest_qr_data
            payload_with_qr["qr_payload"] = self.latest_qr_data
        self.video_thread.telemetry_data = payload_with_qr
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
        battery = first_number(telemetry_payload, "iha_batarya", "battery")
        if battery is not None:
            self.battery_bar.setValue(max(0, min(100, int(battery))))
            self.battery_readout.display(f"{battery:.0f}")
            self.header_battery_label.setText(f"{battery:.0f}%")
        self._refresh_header_mode(telemetry_payload.get("mode"))
        if heading is not None:
            heading_int = int(heading) % 360
            self.heading_dial.setValue(heading_int)
            self.heading_lcd.display(heading_int)
        if roll is not None:
            self.dynamic_roll.setText(f"{roll:+.1f}°")
        if pitch is not None:
            self.dynamic_pitch.setText(f"{pitch:+.1f}°")
        if yaw is not None:
            self.dynamic_yaw.setText(f"{yaw:.1f}°")
        self.dynamic_gps.setText("3D fix")
        self.gps_status_label.setText("3D FIX")
        if groundspeed is not None:
            self.dynamic_range.setText(f"{int(groundspeed * 10)} m")
        try:
            self.latest_aircraft_lat = float(
                first_number(telemetry_payload, "iha_enlem", "lat", "enlem")
            )
            self.latest_aircraft_lon = float(
                first_number(telemetry_payload, "iha_boylam", "lon", "boylam")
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
        self.qr_status_label.setText(qr_data if qr_data else "Searching")
        self._update_competition_snapshot(payload_with_qr)
        self._evaluate_hss_proximity()
        self._publish_telemetry_to_map()
        self._maybe_schedule_corridor_for_telemetry()

    def _get_active_flight_mode(self):
        for mode_button in self.flight_mode_buttons.buttons():
            if mode_button.isChecked():
                return mode_button.text()
        return ""

    def eventFilter(self, obj, event):
        """Keep the empty-table hint sized to the rival table's viewport."""
        if obj is self.enemy_table.viewport() and event.type() == QEvent.Resize:
            vp = self.enemy_table.viewport()
            self.enemy_placeholder.setGeometry(vp.geometry())
        return super().eventFilter(obj, event)

    def _refresh_header_mode(self, reported_mode=None):
        """Top-bar mode: the vehicle's reported mode if telemetry has one, else the selection."""
        text = str(reported_mode).upper() if reported_mode else self._get_active_flight_mode()
        self.header_mode_label.setText(text or "--")

    def set_connection_status(self, is_connected):
        if is_connected:
            self.connection_indicator.setStyleSheet(theme.dot_style(theme.OK))
            self.connection_text_label.setText("CONNECTED")
            self.connection_text_label.setStyleSheet(LINK_OK_STYLE)
            self._set_data_flow_alive(True)
        else:
            self.connection_indicator.setStyleSheet(theme.dot_style(theme.DANGER))
            self.connection_text_label.setText("NO LINK")
            self.connection_text_label.setStyleSheet(LINK_DOWN_STYLE)
            self.dynamic_gps.setText("No fix")
            self.gps_status_label.setText("NO FIX")
            self._set_data_flow_alive(False)

    def set_server_status(self, is_online):
        self.server_online = bool(is_online)
        if self.server_online:
            self.server_status_label.setText("ONLINE")
            self.server_indicator.setStyleSheet(theme.dot_style(theme.OK))
        else:
            self.server_status_label.setText("OFFLINE")
            self.server_indicator.setStyleSheet(theme.dot_style(theme.DANGER))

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
        self.hss_status_label.setText(str(message).removeprefix("HSS ").strip())
        if danger:
            self.hss_status_label.setStyleSheet(HSS_DANGER_STYLE)
        else:
            self.hss_status_label.setStyleSheet(HSS_NORMAL_STYLE)

    def _set_hss_alarm_visual(self, active):
        if active:
            self.hss_status_label.setStyleSheet(HSS_DANGER_STYLE)
            if self.map_view is not None:
                self.map_view.setStyleSheet(MAP_ALARM_STYLE)
        else:
            if self.map_view is not None:
                self.map_view.setStyleSheet("")

    def _map_hss_zone_to_radar(self, zone):
        return hss_zone_to_normalized(zone, self.flight_area_bounds)

    def _evaluate_hss_proximity(self):
        if self.latest_aircraft_lat is None or self.latest_aircraft_lon is None:
            return
        if not self.hss_zones:
            self._set_hss_status_text("HSS Pasif")
            self.hss_threat_active = False
            self._set_hss_alarm_visual(False)
            return

        threat_zone_id = hss_threat_zone_id(
            self.latest_aircraft_lat,
            self.latest_aircraft_lon,
            self.hss_zones,
            config.HSS_THREAT_MARGIN_M,
        )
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
        self.telemetry_log.append(f'<span style="color:{LOG_OK};">✔ {message}</span>')

    def handle_qr_data_update(self, qr_data):
        self.latest_qr_data = (qr_data or "").strip()
        self.video_thread.telemetry_data["qr_data"] = self.latest_qr_data
        self.video_thread.telemetry_data["qr_payload"] = self.latest_qr_data
        self.qr_status_label.setText(self.latest_qr_data if self.latest_qr_data else "Searching")
        if self.latest_qr_data:
            self._append_qr_row(self.latest_qr_data, "Sent")
            self._show_qr_toast(f"QR READ  {self.latest_qr_data}")

    def append_telemetry_log_entry(self, line, level, raw_message):
        level_upper = str(level).upper()
        msg_lower = str(raw_message).lower()
        color = LOG_INFO
        if "api post ok" in msg_lower or "http 200" in msg_lower or "başarı" in msg_lower:
            color = LOG_OK
        elif level_upper in ("ERROR", "CRITICAL"):
            color = LOG_ERROR
        self.telemetry_log.append(f'<span style="color:{color};">{line}</span>')

    def _append_qr_row(self, payload, status):
        telemetry = self.video_thread.telemetry_data or {}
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
        highlight = QColor(QR_ROW_HIGHLIGHT)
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

    def _update_competition_snapshot(self, payload):
        """
        Doküman 7.1 alanlarını tercih eder (Unity ``iha_*`` gönderir). Eski ``speed`` alanı km/h
        olduğu için hız olarak kullanılmaz; ``iha_hiz`` / ``groundspeed`` m/s'dir.
        Açı normalizasyonu ve aralık kontrolü ``competition_protocol`` içinde yapılır.
        """
        if self.competition_manager is None:
            return
        num = first_number
        track = self.latest_track
        locking = self.ai_tracking_active and track is not None and track.locking
        cx, cy, bw, bh = track.competition_box() if locking and track is not None else (0, 0, 0, 0)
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
                kilitlenme=1 if locking else 0,
                hedef_merkez_x=cx,
                hedef_merkez_y=cy,
                hedef_genislik=bw,
                hedef_yukseklik=bh,
                gps_saati=gps,
            )
        except Exception as exc:
            logging.getLogger("AquilaGCS").error("Competition snapshot update failed: %s", exc)

    def handle_rivals_update(self, rivals):
        """Sunucudaki rakip İHA konumları → düşman tablosu + koridor hedefi (en yakın rakip)."""
        self.rivals = list(rivals or [])
        self.enemy_table.setRowCount(len(self.rivals))
        self.enemy_placeholder.setVisible(not self.rivals)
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
            nearest = nearest_point(self.latest_aircraft_lat, self.latest_aircraft_lon, self.rivals)
        if nearest is not None:
            self._path_target_lat = float(nearest.enlem)
            self._path_target_lon = float(nearest.boylam)
        else:
            self._path_target_lat = None
            self._path_target_lon = None
        self._schedule_prediction_recompute(False)

    def handle_track_update(self, track: TrackResult):
        """
        VideoThread'deki ortak takip yolunun (target_tracking) sonucu: gimbal komutu + kilit bilgisi.
        Rakip coğrafi konumu pikselden tahmin EDİLMEZ; konumlar sunucudan gelir
        (``handle_rivals_update``).
        """
        self.latest_track = track
        if not self.ai_tracking_active:
            self.send_gimbal_command(0, 0)
            return
        self.send_gimbal_command(track.yaw_cmd, track.pitch_cmd)

    def _on_lock_completed(self, started_wall: float, ended_wall: float):
        """Doküman 8: kilitlenme paketi kilit BİTTİKTEN sonra, kilit başına bir kez gönderilir."""
        self.update_log(
            f"[KİLİT] Kilit bitti ({ended_wall - started_wall:.2f} s) — sunucuya bildiriliyor."
        )
        if self.competition_manager is not None:
            self.competition_manager.send_kilitlenme_bilgisi_async(ended_wall * 1000.0, otonom=True)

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
        for worker in (self.video_thread, self.telemetry_thread):
            worker.requestInterruption()
            worker.wait(1500)
        self.actuator.close()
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
