"""
Teknofest 2026 Savaşan İHA — yarışma sunucusu istemcisi.

«SIHA_Haberlesme_Dokumani_2026_7Vnfu.pdf» ile birebir uyum (bölüm numaraları dokümana aittir):
  - 5.  POST /api/giris            {"kadi", "sifre"} → içerik: takım numarası
  - 6.  GET  /api/sunucusaati      {"gun","saat","dakika","saniye","milisaniye"}
  - 7.  POST /api/telemetri_gonder 1–2 Hz; cevap: sunucusaati + konumBilgileri (rakipler)
  - 8.  POST /api/kilitlenme_bilgisi   kilit bittikten sonra, kilit başına tek paket
  - 9.  POST /api/kamikaze_bilgisi     kamikaze bittikten sonra, tek paket
  - 10. GET  /api/qr_koordinati
  - 11. GET  /api/hss_koordinatlari

Paket kurma / ayrıştırma mantığı ``competition_protocol`` modülündedir (birim testli).
Bağımlılık: requests.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import requests

from competition_protocol import (
    RivalUav,
    TelemetryInput,
    build_kamikaze_packet,
    build_lock_packet,
    build_telemetry_packet,
    ms_from_time_obj,
    parse_login_team_number,
    parse_qr_coordinate,
    parse_telemetry_response,
)

LOGIN_PATH = "/api/giris"
SERVER_TIME_PATH = "/api/sunucusaati"
TELEMETRY_PATH = "/api/telemetri_gonder"
LOCK_INFO_PATH = "/api/kilitlenme_bilgisi"
KAMIKAZE_INFO_PATH = "/api/kamikaze_bilgisi"
QR_COORD_PATH = "/api/qr_koordinati"
HSS_COORD_PATH = "/api/hss_koordinatlari"

LOGIN_USERNAME_FIELD = "kadi"
LOGIN_PASSWORD_FIELD = "sifre"

_HTTP_MEANING = {
    200: "OK",
    204: "Format hatası",
    400: "Bad Request",
    401: "Unauthorized — oturum yok",
    403: "Forbidden",
    404: "Not Found",
    500: "Sunucu hatası",
}

LogFn = Callable[[str], None]
RivalsFn = Callable[[list[RivalUav]], None]


@dataclass
class CompetitionManager:
    """
    Oturum, sunucu saati, 1 Hz telemetri, rakip konumları ve kilitlenme/kamikaze POST'ları.

    ``log`` arayüz log fonksiyonudur (ör. ``main_window.update_log``). ``on_rivals`` her başarılı
    telemetri cevabında rakip listesiyle (kendi takımımız hariç) çağrılır — arka plan thread'inden.
    """

    base_url: str
    log: LogFn
    timeout_sec: float = 2.0
    verify_tls: bool = True
    takim_numarasi: int | None = None
    telemetry_rate_hz: float = 1.0
    on_rivals: RivalsFn | None = None

    _session: requests.Session = field(init=False, repr=False)
    _credentials: tuple[str, str] | None = field(default=None, init=False, repr=False)
    _server_offset_ms: float | None = field(default=None, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _vehicle: TelemetryInput | None = field(default=None, init=False)
    _rivals: list[RivalUav] = field(default_factory=list, init=False)
    _rivals_rx_mono: float | None = field(default=None, init=False)
    _sent_lock_keys: set[int] = field(default_factory=set, init=False)
    _sent_kamikaze_keys: set[int] = field(default_factory=set, init=False)
    _last_build_issue: str = field(default="", init=False)

    _telemetry_thread: threading.Thread | None = field(default=None, init=False)
    _stop_telemetry: threading.Event = field(default_factory=threading.Event, init=False)
    _hss_thread: threading.Thread | None = field(default=None, init=False)
    _stop_hss: threading.Event = field(default_factory=threading.Event, init=False)

    def __post_init__(self) -> None:
        self._session = requests.Session()
        self._session.headers.setdefault("Accept", "application/json")
        self._session.headers.setdefault("Content-Type", "application/json")
        # Doküman 7: en az 1 Hz; 2 Hz üzeri 400 ile reddedilir.
        bounded = max(1.0, min(2.0, float(self.telemetry_rate_hz)))
        if bounded != float(self.telemetry_rate_hz):
            self._emit_log(
                f"[CompetitionManager] telemetry_rate_hz={self.telemetry_rate_hz} kural dışıydı; "
                f"{bounded:.1f} Hz'e çekildi."
            )
        self.telemetry_rate_hz = bounded

    # ------------------------------------------------------------------ yardımcılar

    def _url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"

    def _emit_log(self, msg: str) -> None:
        try:
            self.log(msg)
        except Exception:
            pass

    def _log_http(self, response: requests.Response, context: str) -> None:
        code = response.status_code
        meaning = _HTTP_MEANING.get(code, "Sunucu hatası" if code >= 500 else "")
        snippet = ""
        if code != 200:
            try:
                snippet = " | " + (response.text or "")[:200]
            except Exception:
                snippet = ""
        self._emit_log(f"[CompetitionManager] {context} → HTTP {code} {meaning}{snippet}")

    def _post_json(self, path: str, payload: Any) -> requests.Response | None:
        try:
            return self._session.post(
                self._url(path),
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                timeout=self.timeout_sec,
                verify=self.verify_tls,
            )
        except requests.RequestException as exc:
            self._emit_log(f"[CompetitionManager] POST {path} başarısız: {exc}")
            return None

    def _get(self, path: str) -> requests.Response | None:
        try:
            return self._session.get(
                self._url(path), timeout=self.timeout_sec, verify=self.verify_tls
            )
        except requests.RequestException as exc:
            if "10061" in str(exc) or "Connection refused" in str(exc):
                self._emit_log(f"[CompetitionManager] Sunucu bekleniyor ({path})...")
            else:
                self._emit_log(f"[CompetitionManager] GET {path} başarısız: {exc}")
            return None

    # ------------------------------------------------------------------ oturum (5)

    def login(self, username: str, password: str) -> bool:
        """POST /api/giris. Başarılıysa takım numarası saklanır; oturum çerezi Session'da kalır."""
        self._credentials = (username, password)
        r = self._post_json(
            LOGIN_PATH, {LOGIN_USERNAME_FIELD: username, LOGIN_PASSWORD_FIELD: password}
        )
        if r is None:
            return False
        self._log_http(r, "POST /api/giris")
        if r.status_code != 200:
            return False
        try:
            data: Any = r.json()
        except ValueError:
            data = r.text
        team = parse_login_team_number(data)
        if team is not None:
            self.takim_numarasi = team
            self._emit_log(f"[CompetitionManager] Oturum açıldı. Takım numarası: {team}")
        elif self.takim_numarasi is None:
            self._emit_log(
                "[CompetitionManager] Oturum açıldı ama takım numarası çözülemedi; "
                "AQUILA_TEAM_NUMBER ile verin."
            )
        return True

    def _relogin(self) -> bool:
        if self._credentials is None:
            return False
        self._emit_log("[CompetitionManager] 401 alındı, yeniden oturum açılıyor...")
        return self.login(*self._credentials)

    # ------------------------------------------------------------------ sunucu saati (6)

    def _apply_server_time_obj(self, obj: dict[str, Any], rtt_ms: float = 0.0) -> int | None:
        local_ms = time.time() * 1000.0
        server_ms = ms_from_time_obj(obj, reference_ms=local_ms)
        if server_ms is None:
            return None
        # Cevap yolculuğun yaklaşık ortasında üretildi: yarım RTT kadar ileri al.
        self._server_offset_ms = (server_ms + rtt_ms / 2.0) - local_ms
        return server_ms

    def get_server_time(self) -> int | None:
        """GET /api/sunucusaati — saat objesini okur, yerel saat ile farkı (offset) günceller."""
        t0 = time.monotonic()
        r = self._get(SERVER_TIME_PATH)
        rtt_ms = (time.monotonic() - t0) * 1000.0
        if r is None:
            return None
        self._log_http(r, "GET /api/sunucusaati")
        if r.status_code == 401 and self._relogin():
            return self.get_server_time()
        if r.status_code != 200:
            return None
        try:
            data = r.json()
        except ValueError:
            self._emit_log("[CompetitionManager] Sunucu saati yanıtı JSON değil.")
            return None
        server_ms = self._apply_server_time_obj(data, rtt_ms) if isinstance(data, dict) else None
        if server_ms is None:
            self._emit_log(f"[CompetitionManager] Sunucu saati çözülemedi: {str(data)[:120]}")
            return None
        self._emit_log(
            f"[CompetitionManager] Sunucu saati senkron: offset ≈ {self._server_offset_ms:.1f} ms"
        )
        return server_ms

    @property
    def server_offset_ms(self) -> float | None:
        return self._server_offset_ms

    def synced_time_ms(self, local_ms: float | None = None) -> int:
        """Yerel zamanı (varsayılan: şimdi) sunucu saatine çevirir. Senkron yoksa yerel saat."""
        base = time.time() * 1000.0 if local_ms is None else float(local_ms)
        return int(base + (self._server_offset_ms or 0.0))

    # ------------------------------------------------------------------ telemetri (7)

    def set_vehicle_state(self, state: TelemetryInput) -> None:
        """Son araç durumunu bırakır; 1 Hz döngü bunu okur (çağıran thread bloklanmaz)."""
        with self._lock:
            self._vehicle = state

    def update_telemetry_snapshot(
        self,
        *,
        enlem: float | None,
        boylam: float | None,
        irtifa: float | None,
        dikilme: float,
        yonelme: float,
        yatis: float,
        hiz: float,
        batarya: float | None = None,
        otonom: int = 0,
        kilitlenme: int = 0,
        hedef_merkez_x: int = 0,
        hedef_merkez_y: int = 0,
        hedef_genislik: int = 0,
        hedef_yukseklik: int = 0,
        gps_saati: dict[str, int] | None = None,
    ) -> None:
        """Anahtar kelimeli sarmalayıcı. ``hiz`` m/s yer hızıdır (doküman 7.1)."""
        self.set_vehicle_state(
            TelemetryInput(
                enlem=enlem,
                boylam=boylam,
                irtifa=irtifa,
                dikilme=dikilme,
                yonelme=yonelme,
                yatis=yatis,
                hiz_mps=hiz,
                batarya=batarya,
                otonom=otonom,
                kilitlenme=kilitlenme,
                hedef_merkez_x=hedef_merkez_x,
                hedef_merkez_y=hedef_merkez_y,
                hedef_genislik=hedef_genislik,
                hedef_yukseklik=hedef_yukseklik,
                gps_saati=gps_saati,
            )
        )

    def rivals(self) -> tuple[list[RivalUav], float | None]:
        """(Kendi takımımız hariç rakipler, alındığı ``time.monotonic()`` anı)."""
        with self._lock:
            return list(self._rivals), self._rivals_rx_mono

    def _post_telemetry_once(self) -> None:
        with self._lock:
            vehicle = self._vehicle
        if vehicle is None:
            return
        result = build_telemetry_packet(vehicle, self.takim_numarasi, self.synced_time_ms())
        issue = "; ".join(result.errors + result.warnings)
        if issue and issue != self._last_build_issue:
            self._emit_log(f"[CompetitionManager] Telemetri: {issue}")
        self._last_build_issue = issue
        if not result.ok or result.payload is None:
            return

        t0 = time.monotonic()
        r = self._post_json(TELEMETRY_PATH, result.payload)
        rtt_ms = (time.monotonic() - t0) * 1000.0
        if r is None:
            return
        if r.status_code != 200:
            self._log_http(r, "POST /api/telemetri_gonder")
            if r.status_code == 401:
                self._relogin()
            return
        try:
            data = r.json()
        except ValueError:
            return
        server_time, rivals = parse_telemetry_response(data)
        if server_time is not None:
            self._apply_server_time_obj(server_time, rtt_ms)
        own = self.takim_numarasi
        others = [rv for rv in rivals if rv.takim_numarasi != own]
        with self._lock:
            self._rivals = others
            self._rivals_rx_mono = time.monotonic()
        if self.on_rivals is not None:
            try:
                self.on_rivals(others)
            except Exception as exc:
                self._emit_log(f"[CompetitionManager] on_rivals callback hatası: {exc}")

    def _telemetry_loop(self) -> None:
        interval = 1.0 / self.telemetry_rate_hz
        next_tick = time.monotonic()
        while not self._stop_telemetry.is_set():
            try:
                self._post_telemetry_once()
            except Exception as exc:
                self._emit_log(f"[CompetitionManager] Telemetri döngüsü hatası: {exc}")
            next_tick += interval
            now = time.monotonic()
            if next_tick < now:  # uzun süren istek: kuyruk biriktirme, 2 Hz sınırını aşma
                next_tick = now + interval
            if self._stop_telemetry.wait(timeout=max(0.0, next_tick - now)):
                break

    def start_telemetry_1hz(self) -> None:
        if self._telemetry_thread and self._telemetry_thread.is_alive():
            self._emit_log("[CompetitionManager] Telemetri döngüsü zaten çalışıyor.")
            return
        self._stop_telemetry.clear()
        self._telemetry_thread = threading.Thread(
            target=self._telemetry_loop, name="CompetitionTelemetry", daemon=True
        )
        self._telemetry_thread.start()
        self._emit_log(
            f"[CompetitionManager] Telemetri döngüsü başlatıldı ({self.telemetry_rate_hz:.1f} Hz)."
        )

    def stop_telemetry_1hz(self) -> None:
        self._stop_telemetry.set()
        if self._telemetry_thread:
            self._telemetry_thread.join(timeout=self.timeout_sec + 2.0)
            self._telemetry_thread = None
        self._emit_log("[CompetitionManager] Telemetri döngüsü durduruldu.")

    def start_session(self, username: str, password: str) -> None:
        """Arka planda: giriş → sunucu saati → telemetri döngüsü. UI thread'ini bloklamaz."""

        def _run() -> None:
            while not self.login(username, password):
                if self._stop_telemetry.wait(timeout=3.0):
                    return
            self.get_server_time()
            self.start_telemetry_1hz()

        threading.Thread(target=_run, name="CompetitionSession", daemon=True).start()

    # ------------------------------------------------------------------ kilitlenme (8)

    def send_kilitlenme_bilgisi(
        self, lock_end_local_ms: float, otonom: bool = True
    ) -> requests.Response | None:
        """
        Kilit **bittikten sonra** çağrılır. ``lock_end_local_ms`` yerel ``time.time()*1000``
        cinsindendir; sunucu saatine çevrilip gönderilir. Aynı kilit için ikinci çağrı atlanır.
        """
        key = int(lock_end_local_ms)
        if key in self._sent_lock_keys:
            self._emit_log("[CompetitionManager] Bu kilit için paket zaten gönderildi, atlanıyor.")
            return None
        payload = build_lock_packet(self.synced_time_ms(lock_end_local_ms), otonom=otonom)
        r = self._post_json(LOCK_INFO_PATH, payload)
        if r is None:
            return None
        self._log_http(r, "POST /api/kilitlenme_bilgisi")
        if r.status_code == 401 and self._relogin():
            r = self._post_json(LOCK_INFO_PATH, payload)
            if r is None:
                return None
            self._log_http(r, "POST /api/kilitlenme_bilgisi (tekrar)")
        if r.status_code == 200:
            self._sent_lock_keys.add(key)
        return r

    def send_kilitlenme_bilgisi_async(self, lock_end_local_ms: float, otonom: bool = True) -> None:
        """Video döngüsünden çağrılabilir: HTTP isteği ayrı thread'de yapılır."""
        threading.Thread(
            target=self.send_kilitlenme_bilgisi,
            args=(lock_end_local_ms, otonom),
            name="CompetitionLockPost",
            daemon=True,
        ).start()

    # ------------------------------------------------------------------ kamikaze / QR (9, 10)

    def send_kamikaze_bilgisi(
        self, start_local_ms: float, end_local_ms: float, qr_text: str
    ) -> requests.Response | None:
        key = int(end_local_ms)
        if key in self._sent_kamikaze_keys:
            self._emit_log("[CompetitionManager] Bu kamikaze için paket zaten gönderildi.")
            return None
        payload = build_kamikaze_packet(
            self.synced_time_ms(start_local_ms), self.synced_time_ms(end_local_ms), qr_text
        )
        r = self._post_json(KAMIKAZE_INFO_PATH, payload)
        if r is None:
            return None
        self._log_http(r, "POST /api/kamikaze_bilgisi")
        if r.status_code == 200:
            self._sent_kamikaze_keys.add(key)
        return r

    def get_qr_koordinati(self) -> tuple[float, float] | None:
        r = self._get(QR_COORD_PATH)
        if r is None:
            return None
        self._log_http(r, "GET /api/qr_koordinati")
        if r.status_code != 200:
            return None
        try:
            return parse_qr_coordinate(r.json())
        except ValueError:
            return None

    # ------------------------------------------------------------------ HSS (11)

    def get_hss_koordinatlari(self) -> list[dict[str, Any]]:
        """
        /api/hss_koordinatlari → normalize liste: ``{"id","enlem","boylam","hssYaricap","raw"}``.
        Hakem duyurusu yokken sunucu boş liste döner.
        """
        r = self._get(HSS_COORD_PATH)
        if r is None:
            return []
        if r.status_code != 200:
            self._log_http(r, "GET /api/hss_koordinatlari")
            return []
        try:
            data = r.json()
        except ValueError:
            self._emit_log("[CompetitionManager] HSS yanıtı JSON değil.")
            return []

        rows: list[dict[str, Any]] = []
        if isinstance(data, list):
            rows = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            for key in ("hss_koordinat_bilgileri", "data", "hss"):
                if isinstance(data.get(key), list):
                    rows = [x for x in data[key] if isinstance(x, dict)]
                    break

        normalized: list[dict[str, Any]] = []
        for row in rows:
            try:
                enlem = float(row.get("hssEnlem", row.get("enlem", row.get("lat"))))
                boylam = float(row.get("hssBoylam", row.get("boylam", row.get("lon"))))
                yaricap = float(row.get("hssYaricap", row.get("yaricap", row.get("radius"))))
            except (TypeError, ValueError):
                continue
            normalized.append(
                {
                    "id": row.get("id"),
                    "enlem": enlem,
                    "boylam": boylam,
                    "hssYaricap": yaricap,
                    "raw": row,
                }
            )
        return normalized

    def _hss_poll_loop(
        self,
        interval_sec: float,
        on_update: Callable[[list[dict[str, Any]]], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        poll_interval = max(0.25, float(interval_sec))
        last_count: int | None = None
        next_tick = time.monotonic()
        while not self._stop_hss.is_set():
            zones = self.get_hss_koordinatlari()
            if len(zones) != last_count:
                last_count = len(zones)
                msg = (
                    f"HSS koordinatları alındı: {len(zones)} bölge."
                    if zones
                    else "HSS Pasif (hakem duyurusu bekleniyor)."
                )
                self._emit_log(f"[CompetitionManager] {msg}")
                if on_status is not None:
                    try:
                        on_status(msg)
                    except Exception:
                        pass
            if on_update is not None:
                try:
                    on_update(zones)
                except Exception as exc:
                    self._emit_log(f"[CompetitionManager] HSS callback hatası: {exc}")
            next_tick += poll_interval
            now = time.monotonic()
            if next_tick < now:
                next_tick = now + poll_interval
            if self._stop_hss.wait(timeout=max(0.0, next_tick - now)):
                break

    def start_hss_koordinat_polling(
        self,
        interval_sec: float = 1.0,
        on_update: Callable[[list[dict[str, Any]]], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        if self._hss_thread and self._hss_thread.is_alive():
            self._emit_log("[CompetitionManager] HSS polling zaten çalışıyor.")
            return
        self._stop_hss.clear()
        self._hss_thread = threading.Thread(
            target=self._hss_poll_loop,
            args=(interval_sec, on_update, on_status),
            name="CompetitionHssPolling",
            daemon=True,
        )
        self._hss_thread.start()
        self._emit_log(
            f"[CompetitionManager] HSS polling başlatıldı ({max(0.25, float(interval_sec)):.2f} sn)."
        )

    def stop_hss_koordinat_polling(self) -> None:
        self._stop_hss.set()
        if self._hss_thread:
            self._hss_thread.join(timeout=self.timeout_sec + 2.0)
            self._hss_thread = None
        self._emit_log("[CompetitionManager] HSS polling durduruldu.")

    def shutdown(self) -> None:
        self.stop_telemetry_1hz()
        self.stop_hss_koordinat_polling()
