from dataclasses import dataclass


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

    # API
    api_url: str = "https://httpbin.org/post"
    api_token: str = "REPLACE_WITH_TOKEN"
    api_period_sec: float = 1.0
    api_timeout_sec: float = 2.0

    # Runtime
    log_level: str = "INFO"
    uav_id: str = "AQUILA_01"