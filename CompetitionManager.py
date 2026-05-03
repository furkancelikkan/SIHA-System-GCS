"""
Teknofest 2026 Savaşan İHA — sunucu haberleşme istemcisi.

«SIHA_Haberlesme_Dokumani_2026_7Vnfu.pdf» ile uyum:
  - Telemetri gövdesi, projedeki örneklerle aynı **IHA_*** anahtar adları
    (telemetry_worker.post_lock_success_packet ile tutarlı).
  - PDF metninde farklı anahtar görürseniz aşağıdaki sabitleri güncelleyin.
  - PDF depoya eklenmediyse: dosyayı ``docs/`` altına koyup ``tools/dump_siha_pdf_text.py`` çalıştırın.

Bağımlılık: requests (projede mevcut).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import requests

# -----------------------------------------------------------------------------
# Dokümanla birebir hizalamak için — PDF değiştiyse burayı güncelleyin
# -----------------------------------------------------------------------------

LOGIN_PATH = "/api/giris"
SERVER_TIME_PATH = "/api/sunucusaati"
TELEMETRY_PATH = "/api/telemetri_gonder"
LOCK_INFO_PATH = "/api/kilitlenme_bilgisi"
HSS_COORD_PATH = "/api/hss_koordinatlari"

# Giriş isteği gövdesi (PDF'deki isimlerle aynı olmalı)
LOGIN_USERNAME_FIELD = "kullanici_adi"
LOGIN_PASSWORD_FIELD = "sifre"

# Sunucu yanıtından token çözümleme adayları (ilk bulunan kullanılır)
TOKEN_JSON_KEYS: tuple[str, ...] = ("token", "access_token", "accessToken", "jwt", "Authorization")

# /api/sunucusaati yanıtında zaman (Unix ms) için olası anahtarlar
SERVER_TIME_MS_KEYS: tuple[str, ...] = (
    "sunucu_zamani",
    "sunucuZamani",
    "SunucuZamani",
    "SunucuSaati",
    "server_time_ms",
    "serverTime",
    "zaman",
    "zaman_bilgisi",
)

# Telemetride zaman alanı (PDF 7.1)
TELEMETRY_TIME_FIELD = "gps_saati"

# Telemetri JSON — SIHA dokümanı 7.1 (küçük harf iha_*)
TELEMETRY_FIELD_ENLEM = "iha_enlem"
TELEMETRY_FIELD_BOYLAM = "iha_boylam"
TELEMETRY_FIELD_IRTIFA = "iha_irtifa"
TELEMETRY_FIELD_DIKILME = "iha_dikilme"
TELEMETRY_FIELD_YONELME = "iha_yonelme"
TELEMETRY_FIELD_YATIS = "iha_yatis"
TELEMETRY_FIELD_HIZ = "iha_hiz"
TELEMETRY_FIELD_BATARYA = "iha_batarya"
TELEMETRY_FIELD_LOCK = "iha_kilitlenme"
TELEMETRY_FIELD_HEDEF_X = "hedef_merkez_X"
TELEMETRY_FIELD_HEDEF_Y = "hedef_merkez_Y"
TELEMETRY_FIELD_HEDEF_W = "hedef_genislik"
TELEMETRY_FIELD_HEDEF_H = "hedef_yukseklik"
TELEMETRY_FIELD_QR_PAYLOAD = "qr_payload"

# Takım numarası dokümanda isteniyorsa doldurulur
TELEMETRY_TEAM_FIELD = "takim_numarasi"
TELEMETRY_AUTONOMY_FIELD = "iha_otonom"

# Kilitlenme POST gövdesi — PDF 8.1
KILITLENME_BITIS_FIELD = "kilitlenmeBitisZamani"


LogFn = Callable[[str], None]


def _utc_iso_ms_wall(dt: datetime) -> str:
    """UTC ISO-8601, milisaniye üç hane (özet metin)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _time_parts_utc(dt: datetime) -> dict[str, int]:
    """PDF formatı saat objesi: gun/saat/dakika/saniye/milisaniye (UTC+0)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)
    return {
        "gun": dt.day,
        "saat": dt.hour,
        "dakika": dt.minute,
        "saniye": dt.second,
        "milisaniye": dt.microsecond // 1000,
    }


def _walk_json_values(obj: Any) -> Iterator[Any]:
    """İç içe dict/list içinden tüm değerleri dolaş (zaman anahtarı taraması için)."""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _walk_json_values(v)
    elif isinstance(obj, list):
        for x in obj:
            yield from _walk_json_values(x)
    else:
        yield obj


def _extract_unix_ms_from_payload(data: Any) -> int | None:
    """JSON yanıtından Unix epoch (ms) tamsayısı çıkarmaya çalış."""
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        v = int(data)
        if 1_000_000_000_000 < v < 10_000_000_000_000_000:
            return v
        if 1_000_000_000 < v < 10_000_000_000_000:
            return v
    if isinstance(data, str):
        s = data.strip()
        if s.isdigit():
            return _extract_unix_ms_from_payload(int(s))
        try:
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return int(dt.timestamp() * 1000)
        except ValueError:
            return None
    return None


@dataclass
class CompetitionManager:
    """
    Oturum, sunucu saati, 1 Hz telemetri ve kilitlenme POST'larını yönetir.

    Arayüz logları için ``log`` callable iletir (ör. ``main_window.log_signal.emit`` için
    lambda/ön sarıcı).
    """

    base_url: str
    log: LogFn
    timeout_sec: float = 10.0
    verify_tls: bool = True
    takim_numarasi: int | None = None
    iha_otonom: int = 1
    telemetry_rate_hz: float = 1.0
    hiz_multiplier: float = 1.0
    """PDF ``IHA_hiz`` için birim çarpanı (ör. m/s → km/h ise ``3.6``)."""

    _session: requests.Session = field(init=False, repr=False)
    _token: str | None = field(default=None, init=False)
    _server_offset_ms: float = field(default=0.0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _telemetry_values: dict[str, Any] = field(default_factory=dict, init=False)
    _last_lock_end_ms: int | None = field(default=None, init=False)

    _telemetry_thread: threading.Thread | None = field(default=None, init=False)
    _stop_telemetry: threading.Event = field(default_factory=threading.Event, init=False)
    _hss_thread: threading.Thread | None = field(default=None, init=False)
    _stop_hss: threading.Event = field(default_factory=threading.Event, init=False)

    def __post_init__(self) -> None:
        self._session = requests.Session()
        self._session.headers.setdefault("Accept", "application/json")
        self._session.headers.setdefault("Content-Type", "application/json")
        # Yarışma kuralı: telemetri 1–2 Hz aralığında olmalı.
        bounded = max(1.0, min(2.0, float(self.telemetry_rate_hz)))
        if bounded != float(self.telemetry_rate_hz):
            self._emit_log(
                f"[CompetitionManager] telemetry_rate_hz={self.telemetry_rate_hz} kural dışıydı; {bounded:.1f} Hz'e çekildi."
            )
        self.telemetry_rate_hz = bounded

    def _url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"

    def _emit_log(self, msg: str) -> None:
        try:
            self.log(msg)
        except Exception:
            pass

    def _log_http(self, response: requests.Response, context: str) -> None:
        code = response.status_code
        text = response.reason or ""
        snippet = ""
        try:
            snippet = (response.text or "")[:200]
        except Exception:
            snippet = ""
        if code == 200:
            self._emit_log(f"[CompetitionManager] {context} → HTTP {code} {text}")
        elif code == 204:
            self._emit_log(
                f"[CompetitionManager] {context} → HTTP 204 (Format hatası) {text} | {snippet}"
            )
        elif code == 400:
            self._emit_log(
                f"[CompetitionManager] {context} → HTTP 400 (Bad Request) {text} | {snippet}"
            )
        elif code == 401:
            self._emit_log(
                f"[CompetitionManager] {context} → HTTP 401 (Unauthorized) {text} | {snippet}"
            )
        elif code == 403:
            self._emit_log(
                f"[CompetitionManager] {context} → HTTP 403 (Forbidden) {text} | {snippet}"
            )
        elif code == 404:
            self._emit_log(
                f"[CompetitionManager] {context} → HTTP 404 (Not Found) {text} | {snippet}"
            )
        elif code >= 500:
            self._emit_log(
                f"[CompetitionManager] {context} → HTTP {code} (Sunucu hatası) {text} | {snippet}"
            )
        else:
            self._emit_log(f"[CompetitionManager] {context} → HTTP {code} {text} | {snippet}")

    def set_token(self, token: str) -> None:
        """Elde edilmiş JWT/token'ı manuel ayarlar; tüm isteklerde Authorization kullanılır."""
        self._token = token
        self._session.headers["Authorization"] = f"Bearer {token}"

    def clear_token(self) -> None:
        self._token = None
        self._session.headers.pop("Authorization", None)

    def login(self, username: str, password: str) -> bool:
        """
        POST ``/api/giris`` — kullanıcı adı / şifre ile oturum açar, token'ı saklar.

        Sunucu yanıtında token alanı dokümandaki ada göre değişebilir; :data:`TOKEN_JSON_KEYS`
        ile uyumlu ilk anahtar kullanılır.
        """
        body = {
            LOGIN_USERNAME_FIELD: username,
            LOGIN_PASSWORD_FIELD: password,
        }
        url = self._url(LOGIN_PATH)
        try:
            r = self._session.post(
                url,
                data=json.dumps(body),
                timeout=self.timeout_sec,
                verify=self.verify_tls,
            )
        except requests.RequestException as exc:
            self._emit_log(f"[CompetitionManager] Giriş isteği başarısız: {exc}")
            return False

        self._log_http(r, "POST /api/giris")
        if r.status_code != 200:
            return False

        try:
            data = r.json()
        except json.JSONDecodeError:
            self._emit_log("[CompetitionManager] Giriş yanıtı JSON değil.")
            return False

        token = self._extract_token(data)
        if token:
            self.set_token(token)
            self._emit_log("[CompetitionManager] Oturum açıldı, token header olarak kullanılıyor.")
        else:
            team = None
            if isinstance(data, dict):
                team = data.get("takim_numarasi", data.get("team"))
            if team is not None and self.takim_numarasi is None:
                try:
                    self.takim_numarasi = int(team)
                except (TypeError, ValueError):
                    pass
            self._emit_log(
                "[CompetitionManager] Oturum açıldı (session/cookie modu, token dönmedi)."
            )
        return True

    def _extract_token(self, data: Any) -> str | None:
        if isinstance(data, dict):
            if "data" in data and isinstance(data["data"], dict):
                inner = self._extract_token(data["data"])
                if inner:
                    return inner
            for key in TOKEN_JSON_KEYS:
                if key in data and data[key]:
                    val = data[key]
                    if isinstance(val, str) and val.startswith("Bearer "):
                        return val.split(" ", 1)[1].strip()
                    if isinstance(val, str):
                        return val
        return None

    # --- Sunucu saati ---

    def get_server_time(self) -> int | None:
        """
        GET ``/api/sunucusaati`` — sunucu zamanını (Unix ms) okur ve
        yerel saat düzeltmesi için ``_server_offset_ms`` farkını günceller.

        Dönüş: sunucu Unix zamanı (ms) veya çözülemezse ``None``.
        """
        url = self._url(SERVER_TIME_PATH)
        try:
            r = self._session.get(url, timeout=self.timeout_sec, verify=self.verify_tls)
        except requests.RequestException as exc:
            self._emit_log(f"[CompetitionManager] Sunucu saati isteği başarısız: {exc}")
            return None

        self._log_http(r, "GET /api/sunucusaati")
        if r.status_code != 200:
            return None

        try:
            data = r.json()
        except json.JSONDecodeError:
            self._emit_log("[CompetitionManager] Sunucu saati yanıtı JSON değil.")
            return None

        server_ms = self._parse_server_time_body(data)
        if server_ms is None:
            self._emit_log(
                "[CompetitionManager] Sunucu zamanı alanı çözülemedi (SERVER_TIME_MS_KEYS / doküman)."
            )
            return None

        local_ms = time.time() * 1000.0
        self._server_offset_ms = float(server_ms) - local_ms
        self._emit_log(
            f"[CompetitionManager] Sunucu saati senkron: offset ≈ {self._server_offset_ms:.1f} ms"
        )
        return server_ms

    def synced_time_ms(self) -> int:
        """Sunucu ile hizalanmış tahmini Unix zamanı (ms)."""
        return int(time.time() * 1000 + self._server_offset_ms)

    def synced_time_utc_iso(self) -> str:
        """Telemetride kullanılmak üzere UTC ISO string (ms hassasiyetinde metin)."""
        ms = self.synced_time_ms()
        dt = datetime.fromtimestamp(ms / 1000.0, tz=UTC)
        return _utc_iso_ms_wall(dt)

    def _parse_server_time_body(self, data: Any) -> int | None:
        if isinstance(data, dict):
            for key in SERVER_TIME_MS_KEYS:
                if key in data:
                    ms = _extract_unix_ms_from_payload(data[key])
                    if ms is not None:
                        return ms
            if "data" in data:
                inner = self._parse_server_time_body(data["data"])
                if inner is not None:
                    return inner

        for v in _walk_json_values(data):
            if isinstance(v, dict):
                continue
            ms = _extract_unix_ms_from_payload(v)
            if ms is not None:
                return ms
        return None

    # --- Telemetri (1 Hz) ---

    def update_telemetry_snapshot(
        self,
        *,
        enlem: float,
        boylam: float,
        irtifa: float,
        dikilme: float,
        yonelme: float,
        yatis: float,
        hiz: float,
        batarya: float = 100.0,
        kilitlenme: int = 0,
        hedef_merkez_x: int = 0,
        hedef_merkez_y: int = 0,
        hedef_genislik: int = 0,
        hedef_yukseklik: int = 0,
        qr_payload: str | None = None,
    ) -> None:
        """Son bilinen telemetri değerlerini günceller (1 Hz gönderim bunu okur)."""
        with self._lock:
            self._telemetry_values[TELEMETRY_FIELD_ENLEM] = enlem
            self._telemetry_values[TELEMETRY_FIELD_BOYLAM] = boylam
            self._telemetry_values[TELEMETRY_FIELD_IRTIFA] = irtifa
            self._telemetry_values[TELEMETRY_FIELD_DIKILME] = dikilme
            self._telemetry_values[TELEMETRY_FIELD_YONELME] = yonelme
            self._telemetry_values[TELEMETRY_FIELD_YATIS] = yatis
            self._telemetry_values[TELEMETRY_FIELD_HIZ] = hiz
            self._telemetry_values[TELEMETRY_FIELD_BATARYA] = batarya
            self._telemetry_values[TELEMETRY_FIELD_LOCK] = int(kilitlenme)
            self._telemetry_values[TELEMETRY_FIELD_HEDEF_X] = int(hedef_merkez_x)
            self._telemetry_values[TELEMETRY_FIELD_HEDEF_Y] = int(hedef_merkez_y)
            self._telemetry_values[TELEMETRY_FIELD_HEDEF_W] = int(hedef_genislik)
            self._telemetry_values[TELEMETRY_FIELD_HEDEF_H] = int(hedef_yukseklik)
            self._telemetry_values[TELEMETRY_FIELD_QR_PAYLOAD] = (qr_payload or "").strip()

    def _build_telemetry_json(self) -> dict[str, Any]:
        with self._lock:
            snap = dict(self._telemetry_values)
        if TELEMETRY_FIELD_HIZ in snap:
            snap[TELEMETRY_FIELD_HIZ] = float(snap[TELEMETRY_FIELD_HIZ]) * self.hiz_multiplier
        gps_dt = datetime.fromtimestamp(self.synced_time_ms() / 1000.0, tz=UTC)
        snap[TELEMETRY_TIME_FIELD] = _time_parts_utc(gps_dt)
        snap[TELEMETRY_AUTONOMY_FIELD] = int(self.iha_otonom)
        if self.takim_numarasi is not None:
            snap[TELEMETRY_TEAM_FIELD] = self.takim_numarasi
        return snap

    def _post_telemetry_once(self) -> None:
        url = self._url(TELEMETRY_PATH)
        payload = self._build_telemetry_json()
        try:
            r = self._session.post(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                timeout=self.timeout_sec,
                verify=self.verify_tls,
            )
        except requests.RequestException as exc:
            self._emit_log(f"[CompetitionManager] Telemetri gönderilemedi: {exc}")
            return

        self._log_http(r, "POST /api/telemetri_gonder")

    def _telemetry_loop(self) -> None:
        next_tick = time.monotonic()
        interval = 1.0 / max(1.0, min(2.0, float(self.telemetry_rate_hz)))
        while not self._stop_telemetry.is_set():
            self._post_telemetry_once()
            next_tick += interval
            delay = max(0.0, next_tick - time.monotonic())
            if self._stop_telemetry.wait(timeout=delay):
                break

    def start_telemetry_1hz(self) -> None:
        """Telemetri döngüsü başlatır (kural gereği 1–2 Hz arası)."""
        if self._telemetry_thread and self._telemetry_thread.is_alive():
            self._emit_log("[CompetitionManager] Telemetri döngüsü zaten çalışıyor.")
            return

        self._stop_telemetry.clear()
        self._telemetry_thread = threading.Thread(
            target=self._telemetry_loop,
            name="CompetitionTelemetry1Hz",
            daemon=True,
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

    # --- Kilitlenme ---

    def send_kilitlenme_bilgisi(
        self,
        bitis_zamani: str | int | float,
        extra_fields: Mapping[str, Any] | None = None,
    ) -> requests.Response | None:
        """
        PDF 8.1'e göre kilitlenme paketi gönderir:
        ``{"kilitlenmeBitisZamani": {...}, "otonom_kilitlenme": 1}``
        """
        return self.send_kilitlenme_bitis_once(bitis_zamani, extra_fields=extra_fields)

    def send_kilitlenme_bitis_once(
        self,
        bitis_zamani: str | int | float,
        extra_fields: Mapping[str, Any] | None = None,
    ) -> requests.Response | None:
        """
        Kilitlenme sona erdiğinde tek seferlik bildirim gönderir.
        Gövde: bitiş zamanı + ``otonom_kilitlenme: 1``.
        """
        if isinstance(bitis_zamani, str):
            now_key = hash(bitis_zamani)
            normalized_time: str | dict[str, int] = bitis_zamani
        else:
            x = float(bitis_zamani)
            normalized_ms = int(x if x > 1e12 else x * 1000)
            now_key = normalized_ms
            dt = datetime.fromtimestamp(normalized_ms / 1000.0, tz=UTC)
            normalized_time = _time_parts_utc(dt)

        if self._last_lock_end_ms == now_key:
            self._emit_log(
                "[CompetitionManager] Kilit bitiş paketi zaten gönderilmiş, tekrar atlanıyor."
            )
            return None

        payload: dict[str, Any] = {
            KILITLENME_BITIS_FIELD: normalized_time,
            "otonom_kilitlenme": 1,
        }
        if extra_fields:
            payload.update(dict(extra_fields))

        url = self._url(LOCK_INFO_PATH)
        try:
            r = self._session.post(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                timeout=self.timeout_sec,
                verify=self.verify_tls,
            )
        except requests.RequestException as exc:
            self._emit_log(f"[CompetitionManager] Kilit bitiş isteği başarısız: {exc}")
            return None

        self._log_http(r, "POST /api/kilitlenme_bilgisi (bitis)")
        if r.status_code == 200:
            self._last_lock_end_ms = now_key
        return r

    def get_hss_koordinatlari(self) -> list[dict[str, Any]]:
        """
        ``/api/hss_koordinatlari`` verisini çeker; hssYaricap dahil normalize bir liste döner.
        Beklenen çıktı örnek öğesi: ``{\"enlem\": ..., \"boylam\": ..., \"hssYaricap\": ...}``
        """
        url = self._url(HSS_COORD_PATH)
        try:
            r = self._session.get(url, timeout=self.timeout_sec, verify=self.verify_tls)
        except requests.RequestException as exc:
            if "10061" in str(exc):
                self._emit_log("[CompetitionManager] Sunucu Bekleniyor...")
            else:
                self._emit_log(f"[CompetitionManager] HSS isteği başarısız: {exc}")
            return []

        self._log_http(r, "GET /api/hss_koordinatlari")
        if r.status_code != 200:
            return []

        try:
            data = r.json()
        except json.JSONDecodeError:
            self._emit_log("[CompetitionManager] HSS yanıtı JSON değil.")
            return []

        rows: list[dict[str, Any]] = []
        if isinstance(data, list):
            rows = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            if isinstance(data.get("hss_koordinat_bilgileri"), list):
                rows = [x for x in data["hss_koordinat_bilgileri"] if isinstance(x, dict)]
            elif isinstance(data.get("data"), list):
                rows = [x for x in data["data"] if isinstance(x, dict)]
            elif isinstance(data.get("hss"), list):
                rows = [x for x in data["hss"] if isinstance(x, dict)]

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
        if not normalized:
            self._emit_log("[CompetitionManager] HSS Pasif (hakem duyurusu bekleniyor).")
        else:
            self._emit_log(
                f"[CompetitionManager] HSS koordinatları alındı: {len(normalized)} bölge."
            )
        return normalized

    def _hss_poll_loop(
        self,
        interval_sec: float,
        on_update: Callable[[list[dict[str, Any]]], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        poll_interval = max(0.25, float(interval_sec))
        next_tick = time.monotonic()
        while not self._stop_hss.is_set():
            if on_status is not None:
                try:
                    on_status("HSS Verileri Senkronize Ediliyor...")
                except Exception:
                    pass
            zones = self.get_hss_koordinatlari()
            if on_update is not None:
                try:
                    on_update(zones)
                except Exception as exc:
                    self._emit_log(f"[CompetitionManager] HSS callback hatası: {exc}")
            next_tick += poll_interval
            delay = max(0.0, next_tick - time.monotonic())
            if self._stop_hss.wait(timeout=delay):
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
