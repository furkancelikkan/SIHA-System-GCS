"""
Teknofest 2026 Savaşan İHA haberleşme dokümanı — saf protokol yardımcıları (ağ / Qt yok).

Kaynak: ``SIHA_Haberlesme_Dokumani_2026_7Vnfu.pdf``
  - 6.   Sunucu saati objesi: ``{"gun","saat","dakika","saniye","milisaniye"}``
  - 7.1  Telemetri alanları ve geçerli aralıklar (aralık dışı tek alan tüm paketi geçersiz kılar)
  - 7.3  Telemetri cevabı: ``sunucusaati`` + ``konumBilgileri`` (rakip İHA konumları)
  - 8.1  Kilitlenme paketi, 9.1 kamikaze paketi

``CompetitionManager`` bu modülü kullanır; mantık burada olduğu için birim testle doğrulanır.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

TimeObj = dict[str, int]

TIME_KEYS: tuple[str, ...] = ("gun", "saat", "dakika", "saniye", "milisaniye")


# ---------------------------------------------------------------------------
# Sunucu saati
# ---------------------------------------------------------------------------


def time_obj_from_ms(epoch_ms: float, include_day: bool = True) -> TimeObj:
    """Unix ms → doküman saat objesi (UTC+0). ``include_day=False``: gps_saati / kilitlenme formatı."""
    dt = datetime.fromtimestamp(float(epoch_ms) / 1000.0, tz=UTC)
    obj: TimeObj = {}
    if include_day:
        obj["gun"] = dt.day
    obj["saat"] = dt.hour
    obj["dakika"] = dt.minute
    obj["saniye"] = dt.second
    obj["milisaniye"] = dt.microsecond // 1000
    return obj


def is_time_obj(obj: Any) -> bool:
    return isinstance(obj, dict) and all(k in obj for k in ("saat", "dakika", "saniye"))


def ms_from_time_obj(obj: dict[str, Any], reference_ms: float) -> int | None:
    """
    Doküman saat objesi → Unix ms. Obje yıl/ay taşımadığı için ``reference_ms`` (yerel UTC saat)
    çevresindeki en yakın tarih seçilir; gün/ay dönümü (ör. 23:59 → 00:00) doğru çözülür.
    """
    try:
        saat = int(obj["saat"])
        dakika = int(obj["dakika"])
        saniye = int(obj["saniye"])
        milisaniye = int(obj.get("milisaniye", 0))
        gun = obj.get("gun")
        gun_i = int(gun) if gun is not None else None
    except (KeyError, TypeError, ValueError):
        return None

    ref = datetime.fromtimestamp(float(reference_ms) / 1000.0, tz=UTC)
    candidates: list[datetime] = []
    if gun_i is None:
        for day_shift in (-1, 0, 1):
            base = ref + timedelta(days=day_shift)
            candidates.append(base.replace(hour=0, minute=0, second=0, microsecond=0))
    else:
        for month_shift in (-1, 0, 1):
            year = ref.year
            month = ref.month + month_shift
            if month == 0:
                year, month = year - 1, 12
            elif month == 13:
                year, month = year + 1, 1
            try:
                candidates.append(datetime(year, month, gun_i, tzinfo=UTC))
            except ValueError:
                continue
    if not candidates:
        return None

    offset = timedelta(hours=saat, minutes=dakika, seconds=saniye, milliseconds=milisaniye)
    best = min((c + offset for c in candidates), key=lambda d: abs((d - ref).total_seconds()))
    return int(best.timestamp() * 1000)


# ---------------------------------------------------------------------------
# Telemetri paketi (7.1)
# ---------------------------------------------------------------------------


def wrap_pm180(deg: float) -> float:
    """Herhangi bir açıyı (-180, 180] aralığına indirger (Unity eulerAngles 0..360 verir)."""
    d = math.fmod(float(deg), 360.0)
    if d > 180.0:
        d -= 360.0
    elif d <= -180.0:
        d += 360.0
    return d


def wrap_0_360(deg: float) -> float:
    d = math.fmod(float(deg), 360.0)
    if d < 0.0:
        d += 360.0
    return d


@dataclass
class TelemetryInput:
    """Ham araç durumu. Açılar herhangi bir aralıkta gelebilir; paket kurulurken normalize edilir."""

    enlem: float | None
    boylam: float | None
    irtifa: float | None
    dikilme: float = 0.0
    yonelme: float = 0.0
    yatis: float = 0.0
    hiz_mps: float = 0.0
    batarya: float | None = None
    otonom: int = 0
    kilitlenme: int = 0
    hedef_merkez_x: int = 0
    hedef_merkez_y: int = 0
    hedef_genislik: int = 0
    hedef_yukseklik: int = 0
    gps_saati: TimeObj | None = None


@dataclass
class TelemetryBuildResult:
    payload: dict[str, Any] | None
    errors: list[str]
    warnings: list[str]

    @property
    def ok(self) -> bool:
        return self.payload is not None and not self.errors


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def build_telemetry_packet(
    inp: TelemetryInput, takim_numarasi: int | None, fallback_time_ms: float
) -> TelemetryBuildResult:
    """
    Doküman 7.1'e uygun paket kurar. Düzeltilebilen sorunlar (açı sarma, ±90 kırpma, hedef alanı
    sıfırken kilitlenme=1) ``warnings`` ile düzeltilir; düzeltilemeyenler (konum yok, takım no yok)
    ``errors`` ile paketi iptal eder — geçersiz paket sunucuya hiç gönderilmez.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if takim_numarasi is None:
        errors.append("takim_numarasi yok (önce /api/giris)")
    if not (_finite(inp.enlem) and -90.0 <= float(inp.enlem) <= 90.0):  # type: ignore[arg-type]
        errors.append(f"iha_enlem geçersiz: {inp.enlem!r}")
    if not (_finite(inp.boylam) and -180.0 <= float(inp.boylam) <= 180.0):  # type: ignore[arg-type]
        errors.append(f"iha_boylam geçersiz: {inp.boylam!r}")
    if not _finite(inp.irtifa):
        errors.append(f"iha_irtifa geçersiz: {inp.irtifa!r}")

    for name, val in (
        ("iha_dikilme", inp.dikilme),
        ("iha_yonelme", inp.yonelme),
        ("iha_yatis", inp.yatis),
        ("iha_hiz", inp.hiz_mps),
    ):
        if not _finite(val):
            errors.append(f"{name} sayı değil: {val!r}")
    if errors:
        return TelemetryBuildResult(None, errors, warnings)

    def pm90(name: str, raw: float) -> float:
        wrapped = wrap_pm180(raw)
        if wrapped > 90.0 or wrapped < -90.0:
            warnings.append(f"{name}={wrapped:.1f}° ±90 dışında, kırpıldı")
            return max(-90.0, min(90.0, wrapped))
        return wrapped

    dikilme = pm90("iha_dikilme", inp.dikilme)
    yatis = pm90("iha_yatis", inp.yatis)
    yonelme = wrap_0_360(inp.yonelme)

    hiz = float(inp.hiz_mps)
    if hiz < 0.0:
        warnings.append("iha_hiz negatifti; mutlak değer alındı (yönsüz yer hızı)")
        hiz = abs(hiz)

    if inp.batarya is None or not _finite(inp.batarya):
        warnings.append("iha_batarya bilinmiyor; 0 gönderiliyor")
        batarya = 0.0
    else:
        batarya = max(0.0, min(100.0, float(inp.batarya)))

    hedef = [
        max(0, int(inp.hedef_merkez_x)),
        max(0, int(inp.hedef_merkez_y)),
        max(0, int(inp.hedef_genislik)),
        max(0, int(inp.hedef_yukseklik)),
    ]
    kilit = 1 if int(inp.kilitlenme) else 0
    if kilit and (hedef[2] == 0 or hedef[3] == 0):
        warnings.append("iha_kilitlenme=1 ama hedef alanı sıfır; kilitlenme=0 gönderiliyor")
        kilit = 0
    if not kilit:
        hedef = [0, 0, 0, 0]

    if inp.gps_saati is not None and is_time_obj(inp.gps_saati):
        gps = {k: int(inp.gps_saati[k]) for k in ("saat", "dakika", "saniye")}
        gps["milisaniye"] = int(inp.gps_saati.get("milisaniye", 0))
    else:
        warnings.append("gps_saati araçtan gelmedi; senkron saat kullanıldı")
        gps = time_obj_from_ms(fallback_time_ms, include_day=False)

    payload: dict[str, Any] = {
        "takim_numarasi": int(takim_numarasi),  # type: ignore[arg-type]
        "iha_enlem": float(inp.enlem),  # type: ignore[arg-type]
        "iha_boylam": float(inp.boylam),  # type: ignore[arg-type]
        "iha_irtifa": float(inp.irtifa),  # type: ignore[arg-type]
        "iha_dikilme": round(dikilme, 2),
        "iha_yonelme": round(yonelme, 2),
        "iha_yatis": round(yatis, 2),
        "iha_hiz": round(hiz, 2),
        "iha_batarya": int(round(batarya)),
        "iha_otonom": 1 if int(inp.otonom) else 0,
        "iha_kilitlenme": kilit,
        "hedef_merkez_X": hedef[0],
        "hedef_merkez_Y": hedef[1],
        "hedef_genislik": hedef[2],
        "hedef_yukseklik": hedef[3],
        "gps_saati": gps,
    }
    return TelemetryBuildResult(payload, errors, warnings)


# ---------------------------------------------------------------------------
# Telemetri cevabı (7.3) — rakip İHA konumları
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RivalUav:
    takim_numarasi: int
    enlem: float
    boylam: float
    irtifa: float
    dikilme: float
    yonelme: float
    yatis: float
    hiz: float
    zaman_farki_ms: int
    """Konum verisinin sunucu saatine göre yaşı (ms). Tahmin/gecikme kompanzasyonu için."""


def parse_telemetry_response(data: Any) -> tuple[TimeObj | None, list[RivalUav]]:
    """``{"sunucusaati": {...}, "konumBilgileri": [...]}`` → (sunucu saati, rakipler)."""
    if not isinstance(data, dict):
        return None, []
    server_time = data.get("sunucusaati")
    st = server_time if is_time_obj(server_time) else None

    rivals: list[RivalUav] = []
    rows = data.get("konumBilgileri")
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                rivals.append(
                    RivalUav(
                        takim_numarasi=int(row["takim_numarasi"]),
                        enlem=float(row["iha_enlem"]),
                        boylam=float(row["iha_boylam"]),
                        irtifa=float(row.get("iha_irtifa", 0.0)),
                        dikilme=float(row.get("iha_dikilme", 0.0)),
                        yonelme=float(row.get("iha_yonelme", 0.0)),
                        yatis=float(row.get("iha_yatis", 0.0)),
                        # Doküman cevapta "iha_hizi" yazıyor; istekte "iha_hiz". İkisi de kabul.
                        hiz=float(row.get("iha_hizi", row.get("iha_hiz", 0.0))),
                        zaman_farki_ms=int(row.get("zaman_farki", 0)),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
    return st, rivals


def parse_login_team_number(data: Any) -> int | None:
    """Doküman 5: başarılı girişte içerik olarak takım numarası döner (çıplak sayı veya obje)."""
    if isinstance(data, bool):
        return None
    if isinstance(data, int):
        return data
    if isinstance(data, str) and data.strip().isdigit():
        return int(data.strip())
    if isinstance(data, dict):
        for key in ("takim_numarasi", "takimNumarasi", "takim_no", "team"):
            if key in data:
                return parse_login_team_number(data[key])
    return None


# ---------------------------------------------------------------------------
# Kilitlenme (8.1) / kamikaze (9.1) / QR (10.1)
# ---------------------------------------------------------------------------


def build_lock_packet(lock_end_server_ms: float, otonom: bool = True) -> dict[str, Any]:
    return {
        "kilitlenmeBitisZamani": time_obj_from_ms(lock_end_server_ms, include_day=False),
        "otonom_kilitlenme": 1 if otonom else 0,
    }


def build_kamikaze_packet(
    start_server_ms: float, end_server_ms: float, qr_text: str
) -> dict[str, Any]:
    # Not: dokümandaki örnekte anahtar "qrMetni " (sonda boşluk) yazılmış; bunun yazım hatası
    # olduğu varsayılıyor. Yarışma öncesi hakemlerle teyit edin.
    return {
        "kamikazeBaslangicZamani": time_obj_from_ms(start_server_ms, include_day=False),
        "kamikazeBitisZamani": time_obj_from_ms(end_server_ms, include_day=False),
        "qrMetni": str(qr_text),
    }


def parse_qr_coordinate(data: Any) -> tuple[float, float] | None:
    if not isinstance(data, dict):
        return None
    try:
        return float(data["qrEnlem"]), float(data["qrBoylam"])
    except (KeyError, TypeError, ValueError):
        return None
