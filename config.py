"""
Uygulama yapılandırması: donanım / API dataclass (main.py) ve GCS sabitleri (gui_main.py).

GCS değerleri ortam değişkeni ile geçersiz kılınabilir (AQUILA_*).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# GCS / gui_main — UDP, zamanlayıcılar, geofence, HSS, koridor, GUIDED
# ---------------------------------------------------------------------------

UDP_BIND_HOST: str = os.getenv("AQUILA_BIND_HOST", "127.0.0.1").strip() or "127.0.0.1"

# Video JPEG akışı (VideoThread). Unity UnityVideoSender 5000'e gönderir;
# 14550 MAVLink dinleyicisine ayrılmıştır, çakışmaması için video 5000'de.
VIDEO_STREAM_UDP_PORT: int = int(os.getenv("AQUILA_VIDEO_UDP_PORT", "5000"))
VIDEO_SOCKET_TIMEOUT_SEC: float = float(os.getenv("AQUILA_VIDEO_SOCK_TIMEOUT", "0.03"))
VIDEO_RECV_MAX_BYTES: int = int(os.getenv("AQUILA_VIDEO_RECV_MAX", "65536"))
VIDEO_FRAME_STALE_SEC: float = float(os.getenv("AQUILA_VIDEO_FRAME_STALE_SEC", "1.0"))
VIDEO_DISPLAY_WIDTH: int = int(os.getenv("AQUILA_VIDEO_DISPLAY_W", "800"))
VIDEO_DISPLAY_HEIGHT: int = int(os.getenv("AQUILA_VIDEO_DISPLAY_H", "600"))
VIDEO_LABEL_MIN_WIDTH: int = int(os.getenv("AQUILA_VIDEO_LABEL_MIN_W", "700"))
VIDEO_LABEL_MIN_HEIGHT: int = int(os.getenv("AQUILA_VIDEO_LABEL_MIN_H", "500"))

# Unity / SITL telemetri (TelemetryThread)
TELEMETRY_UDP_PORT: int = int(os.getenv("AQUILA_TELEMETRY_UDP_PORT", "14552"))
TELEMETRY_SOCKET_TIMEOUT_SEC: float = float(os.getenv("AQUILA_TELEMETRY_SOCK_TIMEOUT", "0.2"))
TELEMETRY_RECV_MAX_BYTES: int = int(os.getenv("AQUILA_TELEMETRY_RECV_MAX", "8192"))
TELEMETRY_LINK_DEAD_SEC: float = float(os.getenv("AQUILA_TELEMETRY_LINK_DEAD_SEC", "1.0"))

# Gimbal UDP (JSON)
CONTROL_UDP_PORT: int = int(os.getenv("AQUILA_CONTROL_UDP_PORT", "14551"))

# MAVLink komut çıkışı (udpout)
MAVLINK_OUT_PORT: int = int(os.getenv("AQUILA_MAVLINK_OUT_PORT", "14553"))
MAVLINK_TARGET_SYSTEM: int = int(os.getenv("AQUILA_MAVLINK_TARGET_SYSTEM", "1"))
MAVLINK_TARGET_COMPONENT: int = int(os.getenv("AQUILA_MAVLINK_TARGET_COMPONENT", "1"))


def mavlink_out_connection() -> str:
    return os.getenv(
        "AQUILA_MAVLINK_OUT",
        f"udpout:{UDP_BIND_HOST}:{MAVLINK_OUT_PORT}",
    ).strip()


def control_udp_addr() -> tuple[str, int]:
    return UDP_BIND_HOST, CONTROL_UDP_PORT


# Kutsal sınır (operasyon alanı) — derece
GEOFENCE_MIN_LAT: float = float(os.getenv("AQUILA_GEOFENCE_MIN_LAT", "40.962500"))
GEOFENCE_MAX_LAT: float = float(os.getenv("AQUILA_GEOFENCE_MAX_LAT", "41.037500"))
GEOFENCE_MIN_LON: float = float(os.getenv("AQUILA_GEOFENCE_MIN_LON", "28.962500"))
GEOFENCE_MAX_LON: float = float(os.getenv("AQUILA_GEOFENCE_MAX_LON", "29.037500"))

# Yarışma / hakem API
COMPETITION_API_BASE_URL_DEFAULT: str = os.getenv(
    "AQUILA_API_BASE_URL_DEFAULT", "http://127.0.0.25:5000"
).strip()


# Yarışma sunucusu kimlik bilgileri (doküman 5) — koda yazmayın, ortam değişkeninden verin.
def competition_credentials() -> tuple[str, str]:
    return (
        os.getenv("AQUILA_API_USER", "").strip(),
        os.getenv("AQUILA_API_PASS", ""),
    )


_TEAM_ENV = os.getenv("AQUILA_TEAM_NUMBER", "").strip()
# Girişte sunucu takım numarasını döner; bu değer yalnızca yedek / test içindir.
COMPETITION_TEAM_NUMBER: int | None = int(_TEAM_ENV) if _TEAM_ENV.isdigit() else None

# HSS sunucu yoklaması (gui_main → CompetitionManager)
HSS_POLL_INTERVAL_SEC: float = float(os.getenv("AQUILA_HSS_POLL_SEC", "0.5"))

# HSS yakınlık alarmı: tehdit yarıçapı + bu tampon (m)
HSS_THREAT_MARGIN_M: float = float(os.getenv("AQUILA_HSS_THREAT_MARGIN_M", "10.0"))

# Koridor / harita yeniden hesaplama
CORRIDOR_RECOMPUTE_DEBOUNCE_MS: int = int(os.getenv("AQUILA_CORRIDOR_DEBOUNCE_MS", "450"))
CORRIDOR_TELEMETRY_MIN_MOVE_M: float = float(os.getenv("AQUILA_CORRIDOR_MIN_MOVE_M", "35.0"))

# GUIDED koridor takibi
GUIDED_ROUTE_TIMER_MS: int = int(os.getenv("AQUILA_GUIDED_TIMER_MS", "400"))
GUIDED_ARRIVAL_RADIUS_M: float = float(os.getenv("AQUILA_GUIDED_ARRIVAL_M", "70.0"))
GUIDED_TRIM_START_RADIUS_M: float = float(os.getenv("AQUILA_GUIDED_TRIM_START_M", "45.0"))
GUIDED_DEFAULT_ALT_M: float = float(os.getenv("AQUILA_GUIDED_DEFAULT_ALT_M", "100.0"))

# UI zamanlayıcıları (ms)
CLOCK_TICK_MS: int = int(os.getenv("AQUILA_CLOCK_TICK_MS", "100"))
MAP_TELEMETRY_REFRESH_MS: int = int(os.getenv("AQUILA_MAP_REFRESH_MS", "100"))

# Uçuş izi ve kullanıcı waypoint limiti
FLIGHT_TRACK_MAX_POINTS: int = int(os.getenv("AQUILA_FLIGHT_TRACK_MAX", "250"))
USER_WAYPOINTS_MAX: int = int(os.getenv("AQUILA_USER_WP_MAX", "20"))
MAP_BREADCRUMB_MAX_POINTS: int = int(os.getenv("AQUILA_MAP_BREADCRUMB_MAX", "400"))

# Gimbal komut clamp
GIMBAL_CMD_MAX: int = int(os.getenv("AQUILA_GIMBAL_CMD_MAX", "100"))

# Actuator (gimbal / Unity kontrol UDP): 1 → paket gönderilmez, sadece log yazılır
ACTUATOR_DRY_RUN: bool = os.getenv("AQUILA_ACTUATOR_DRY_RUN", "0") == "1"

# Gösterge / YOLO
AIRSPEED_BAR_MAX: int = int(os.getenv("AQUILA_AIRSPEED_BAR_MAX", "300"))
YOLO_CONFIDENCE: float = float(os.getenv("AQUILA_YOLO_CONF", "0.5"))
YOLO_MODEL_PATH: str = os.getenv("AQUILA_YOLO_MODEL", "yolo11n.pt").strip() or "yolo11n.pt"
# Her N karede bir YOLO çalışır; aradaki karelerde son tespit kullanılır.
YOLO_FRAME_SKIP: int = max(1, int(os.getenv("AQUILA_YOLO_FRAME_SKIP", "1")))
# Hedef sınıfı (varsayılan COCO 4 = airplane). Özel modelde ID/etiketi buradan değiştirin;
# boş bırakılırsa o filtre uygulanmaz.
_TARGET_CLASS_ID_ENV = os.getenv("AQUILA_TARGET_CLASS_ID", "4").strip()
TARGET_CLASS_ID: int | None = int(_TARGET_CLASS_ID_ENV) if _TARGET_CLASS_ID_ENV.isdigit() else None
TARGET_CLASS_LABEL: str | None = os.getenv("AQUILA_TARGET_CLASS_LABEL", "airplane").strip() or None

# Kilitlenme FSM (doküman: 4 sn merkezde tutma, 200 ms tolerans)
LOCK_REQUIRED_SEC: float = float(os.getenv("AQUILA_LOCK_REQUIRED_SEC", "4.0"))
LOCK_LOST_GRACE_SEC: float = float(os.getenv("AQUILA_LOCK_LOST_GRACE_SEC", "0.2"))
LOCK_CENTER_TOLERANCE: float = float(os.getenv("AQUILA_LOCK_CENTER_TOL", "0.15"))
LOCK_MIN_TARGET_AREA_RATIO: float = float(os.getenv("AQUILA_LOCK_MIN_AREA_RATIO", "0.05"))
TRACK_KP: float = float(os.getenv("AQUILA_TRACK_KP", "80.0"))

# Pencere
GCS_WINDOW_WIDTH: int = int(os.getenv("AQUILA_GCS_WINDOW_W", "1400"))
GCS_WINDOW_HEIGHT: int = int(os.getenv("AQUILA_GCS_WINDOW_H", "820"))

# QR tablo vurgusu / toast (ms)
QR_ROW_HIGHLIGHT_MS: int = int(os.getenv("AQUILA_QR_HIGHLIGHT_MS", "1800"))
QR_TOAST_MS: int = int(os.getenv("AQUILA_QR_TOAST_MS", "2200"))


@dataclass(frozen=True)
class Config:
    # Camera
    camera_index: int = 0
    camera_width: int = 1280
    camera_height: int = 720

    # MAVLink (read-only) — yer istasyonu dinleyicisi (SITL örn: udpin:127.0.0.1:14550)
    mavlink_listener_connection: str = "udpin:127.0.0.1:14550"
    mavlink_baud: int = 57600
    mavlink_listener_connect_timeout_sec: float = 5.0
    mavlink_listener_reconnect_sec: float = 10.0

    # Runtime
    log_level: str = "INFO"
