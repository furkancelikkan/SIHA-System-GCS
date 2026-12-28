"""
Coğrafi yardımcılar — arayüzden bağımsız, saf fonksiyonlar (gui_main ve testler kullanır).

``bounds`` sözlüğü: ``{"min_lat", "max_lat", "min_lon", "max_lon"}`` (derece).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

EARTH_RADIUS_M = 6_371_000.0
METERS_PER_DEG_LAT = 111_320.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi * 0.5) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam * 0.5) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(1e-12, 1.0 - a)))
    return EARTH_RADIUS_M * c


def first_number(payload: Mapping[str, Any], *keys: str) -> float | None:
    """Verilen anahtarlardan sayıya çevrilebilen ilk değeri döner (Unity / MAVLink alan adları)."""
    for key in keys:
        v = payload.get(key)
        if v is None:
            continue
        try:
            return float(v)
        except (TypeError, ValueError):
            continue
    return None


def latlon_in_bounds(lat: Any, lon: Any, bounds: Mapping[str, float]) -> bool:
    try:
        la = float(lat)
        lo = float(lon)
    except (TypeError, ValueError):
        return False
    return (bounds["min_lat"] <= la <= bounds["max_lat"]) and (
        bounds["min_lon"] <= lo <= bounds["max_lon"]
    )


def polyline_in_bounds(points: Iterable[Sequence[float]], bounds: Mapping[str, float]) -> bool:
    for pt in points:
        if len(pt) < 2:
            continue
        if not latlon_in_bounds(pt[0], pt[1], bounds):
            return False
    return True


def trim_polyline_start(
    poly: Iterable[Any],
    lat: float | None,
    lon: float | None,
    radius_m: float,
) -> list[list[float]]:
    """Geçerli noktaları ayıklar; İHA'nın ``radius_m`` yakınındaki baştaki noktaları atar."""
    out = [[float(p[0]), float(p[1])] for p in poly if isinstance(p, (list, tuple)) and len(p) >= 2]
    if lat is None or lon is None:
        return out
    while len(out) >= 2 and haversine_m(out[0][0], out[0][1], lat, lon) < radius_m:
        out = out[1:]
    return out


def nearest_point(
    lat: float,
    lon: float,
    candidates: Iterable[Any],
    *,
    lat_attr: str = "enlem",
    lon_attr: str = "boylam",
) -> Any | None:
    """``candidates`` içinden (lat, lon)'a en yakın nesneyi döner."""
    best = None
    best_d: float | None = None
    for c in candidates:
        d = haversine_m(lat, lon, float(getattr(c, lat_attr)), float(getattr(c, lon_attr)))
        if best_d is None or d < best_d:
            best_d, best = d, c
    return best


def hss_threat_zone_id(
    lat: float,
    lon: float,
    zones: Iterable[Mapping[str, Any]],
    margin_m: float,
) -> int | None:
    """İHA herhangi bir HSS dairesinin (yarıçap + tampon) içindeyse o bölgenin ID'si."""
    for zone in zones:
        try:
            zid = int(zone.get("id", 0))
            zlat = float(zone.get("enlem"))  # type: ignore[arg-type]
            zlon = float(zone.get("boylam"))  # type: ignore[arg-type]
            zrad = float(zone.get("hssYaricap"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if haversine_m(lat, lon, zlat, zlon) <= zrad + margin_m:
            return zid
    return None


def hss_zone_to_normalized(
    zone: Mapping[str, Any], bounds: Mapping[str, float]
) -> dict[str, float] | None:
    """HSS bölgesini operasyon alanına göre [-1, 1] x/y ve göreli yarıçapa çevirir (radar)."""
    try:
        lat = float(zone.get("enlem"))  # type: ignore[arg-type]
        lon = float(zone.get("boylam"))  # type: ignore[arg-type]
        radius_m = float(zone.get("hssYaricap"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    lat_span = max(1e-9, bounds["max_lat"] - bounds["min_lat"])
    lon_span = max(1e-9, bounds["max_lon"] - bounds["min_lon"])
    x_norm = max(-1.0, min(1.0, ((lon - bounds["min_lon"]) / lon_span) * 2.0 - 1.0))
    y_norm = max(-1.0, min(1.0, ((lat - bounds["min_lat"]) / lat_span) * 2.0 - 1.0))
    lat_mid = (bounds["min_lat"] + bounds["max_lat"]) * 0.5
    width_m = lon_span * METERS_PER_DEG_LAT * math.cos(math.radians(lat_mid))
    height_m = lat_span * METERS_PER_DEG_LAT
    half_min_m = max(1.0, min(width_m, height_m) * 0.5)
    r_norm = max(0.005, min(1.0, radius_m / half_min_m))
    return {"x": x_norm, "y": y_norm, "r": r_norm}
