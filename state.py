from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Any


@dataclass
class TelemetryState:
    timestamp_utc: str = ""
    lat: float | None = None
    lon: float | None = None
    alt_m: float | None = None
    groundspeed_mps: float | None = None
    airspeed_mps: float | None = None
    heading_deg: float | None = None
    mode: str | None = None
    armed: bool | None = None
    pitch_deg: float | None = None
    roll_deg: float | None = None
    battery_pct: float | None = None
    gps_time_unix_ms: int | None = None  # SYSTEM_TIME (GPS kaynaklı UTC) — telemetri gps_saati
    lock_status: bool = False  # Güvenli iskelet: burada sadece durum alanı tutuluyor.


class SharedState:
    def __init__(self) -> None:
        self._lock = Lock()
        self._telemetry = TelemetryState()
        self._video_fps = 0.0
        self._frame_center_error_px = 0.0  # Basit placeholder metrik

    def update_telemetry(self, **kwargs: Any) -> None:
        with self._lock:
            for key, value in kwargs.items():
                if hasattr(self._telemetry, key):
                    setattr(self._telemetry, key, value)
            self._telemetry.timestamp_utc = datetime.now(UTC).isoformat()

    def update_video_metrics(self, fps: float, center_error_px: float) -> None:
        with self._lock:
            self._video_fps = fps
            self._frame_center_error_px = center_error_px

    def set_lock_status(self, status: bool) -> None:
        with self._lock:
            self._telemetry.lock_status = status
            self._telemetry.timestamp_utc = datetime.now(UTC).isoformat()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "telemetry": asdict(self._telemetry),
                "video_fps": self._video_fps,
                "frame_center_error_px": self._frame_center_error_px,
            }
