from dataclasses import dataclass, asdict
from threading import Lock
from typing import Dict, Any, Optional
from datetime import datetime, timezone


@dataclass
class TelemetryState:
    timestamp_utc: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None
    alt_m: Optional[float] = None
    groundspeed_mps: Optional[float] = None
    airspeed_mps: Optional[float] = None
    heading_deg: Optional[float] = None
    mode: Optional[str] = None
    armed: Optional[bool] = None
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
            self._telemetry.timestamp_utc = datetime.now(timezone.utc).isoformat()

    def update_video_metrics(self, fps: float, center_error_px: float) -> None:
        with self._lock:
            self._video_fps = fps
            self._frame_center_error_px = center_error_px

    def set_lock_status(self, status: bool) -> None:
        with self._lock:
            self._telemetry.lock_status = status
            self._telemetry.timestamp_utc = datetime.now(timezone.utc).isoformat()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "telemetry": asdict(self._telemetry),
                "video_fps": self._video_fps,
                "frame_center_error_px": self._frame_center_error_px,
            }