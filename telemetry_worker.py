import json
import queue
import threading
import time
from datetime import UTC, datetime
from typing import Any

import requests

LOCK_SUCCESS_POST_URL = "https://httpbin.org/post"


def _utc_hhmmss_ms_now() -> str:
    dt = datetime.now(UTC)
    return dt.strftime("%H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def _gps_saati_obj_now() -> dict[str, int]:
    dt = datetime.now(UTC)
    return {
        "saat": dt.hour,
        "dakika": dt.minute,
        "saniye": dt.second,
        "milisaniye": dt.microsecond // 1000,
    }


def post_lock_success_packet(
    state_snapshot: dict[str, Any],
    box_x: int,
    box_y: int,
    box_w: int,
    box_h: int,
    timeout_sec: float = 5.0,
) -> int:
    telemetry = state_snapshot.get("telemetry", {})
    payload = {
        "takim_numarasi": 1,
        "iha_enlem": 41.0,
        "iha_boylam": 29.0,
        "iha_irtifa": telemetry.get("alt_m"),
        "iha_dikilme": 0,
        "iha_yonelme": 0,
        "iha_yatis": 0,
        "iha_hiz": telemetry.get("airspeed_mps"),
        "hedef_merkez_X": box_x,
        "hedef_merkez_Y": box_y,
        "hedef_genislik": box_w,
        "hedef_yukseklik": box_h,
        "iha_kilitlenme": 1,
    }

    response = requests.post(LOCK_SUCCESS_POST_URL, json=payload, timeout=timeout_sec)
    if response.status_code == 200:
        print("✅ [API] JSON PAKETİ SUNUCUYA İLETİLDİ (HTTP 200)")
    return response.status_code


def post_lock_ended_packet(
    state_snapshot: dict[str, Any],
    lock_started_wall: float,
    lock_ended_wall: float,
    timeout_sec: float = 5.0,
) -> int:
    """
    Kilit sona erdi (hedef kaybı). Sunucuya basit JSON ile bildirir; gerçek yarışma URL'si
    ve alan adları SIHA dokümanına göre güncellenmelidir.
    """
    telemetry = state_snapshot.get("telemetry", {})
    payload = {
        "olay": "kilitlenme_sonu",
        "baslangic_zamani_ms": int(lock_started_wall * 1000),
        "bitis_zamani_ms": int(lock_ended_wall * 1000),
        "kilitlenmeBitisZamani": {
            "saat": datetime.fromtimestamp(lock_ended_wall, tz=UTC).hour,
            "dakika": datetime.fromtimestamp(lock_ended_wall, tz=UTC).minute,
            "saniye": datetime.fromtimestamp(lock_ended_wall, tz=UTC).second,
            "milisaniye": int((lock_ended_wall * 1000) % 1000),
        },
        "otonom_kilitlenme": 1,
        "Kilitlenme_Durumu": 0,
        "iha_enlem": 41.0,
        "iha_boylam": 29.0,
        "iha_irtifa": telemetry.get("alt_m"),
        "iha_hiz": telemetry.get("airspeed_mps"),
    }
    response = requests.post(LOCK_SUCCESS_POST_URL, json=payload, timeout=timeout_sec)
    if response.status_code == 200:
        print("✅ [API] KİLİT BİTİŞİ SUNUCUYA İLETİLDİ (HTTP 200)")
    return response.status_code


class TelemetryUploader(threading.Thread):
    """
    1 Hz API POST yapan worker.
    Main loop sadece queue'ya son state snapshot'unu bırakır.
    Böylece network gecikmesi video FPS'i etkilemez.
    """

    def __init__(
        self,
        state_queue: "queue.Queue[dict[str, Any]]",
        stop_event: threading.Event,
        api_url: str,
        api_token: str,
        period_sec: float,
        timeout_sec: float,
        logger,
        uav_id: str,
    ) -> None:
        super().__init__(name="TelemetryUploader", daemon=True)
        self.state_queue = state_queue
        self.stop_event = stop_event
        self.api_url = api_url
        self.api_token = api_token
        self.period_sec = period_sec
        self.timeout_sec = timeout_sec
        self.logger = logger
        self.uav_id = uav_id
        self._latest_state: dict[str, Any] = {}
        # Yarışma kuralı: telemetri frekansı 1–2 Hz.
        self.period_sec = max(0.5, min(1.0, float(self.period_sec)))

    def _drain_queue_keep_latest(self) -> None:
        while True:
            try:
                self._latest_state = self.state_queue.get_nowait()
            except queue.Empty:
                break

    def _build_payload(self) -> dict[str, Any]:
        telemetry = self._latest_state.get("telemetry", {})
        return {
            "takim_numarasi": 1,
            "iha_otonom": 1,
            "gps_saati": _gps_saati_obj_now(),
            "iha_enlem": telemetry.get("lat"),
            "iha_boylam": telemetry.get("lon"),
            "iha_irtifa": telemetry.get("alt_m"),
            "iha_dikilme": 0,
            "iha_yonelme": telemetry.get("heading_deg", 0),
            "iha_yatis": 0,
            "iha_hiz": telemetry.get("groundspeed_mps", 0.0),
            "iha_batarya": 100,
            "iha_kilitlenme": 1 if telemetry.get("lock_status", False) else 0,
            "hedef_merkez_X": 0,
            "hedef_merkez_Y": 0,
            "hedef_genislik": 0,
            "hedef_yukseklik": 0,
            "uav_id": self.uav_id,
        }

    def _post(self, payload: dict[str, Any]) -> None:
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }
        response = requests.post(
            self.api_url,
            headers=headers,
            data=json.dumps(payload),
            timeout=self.timeout_sec,
        )
        response.raise_for_status()

    def run(self) -> None:
        self.logger.info("Telemetry uploader started.")
        next_tick = time.monotonic()

        while not self.stop_event.is_set():
            try:
                self._drain_queue_keep_latest()

                if self._latest_state:
                    payload = self._build_payload()
                    try:
                        self._post(payload)
                        self.logger.info("API POST OK | t=%s", payload.get("timestamp_utc"))
                    except requests.RequestException as exc:
                        self.logger.warning("API POST failed: %s", exc)
            except Exception as exc:
                self.logger.exception("Telemetry uploader: beklenmeyen hata (dongu surer): %s", exc)

            next_tick += self.period_sec
            sleep_s = max(0.0, next_tick - time.monotonic())
            self.stop_event.wait(timeout=sleep_s)

        self.logger.info("Telemetry uploader stopped.")
