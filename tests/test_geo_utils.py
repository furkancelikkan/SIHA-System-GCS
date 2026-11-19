from types import SimpleNamespace
from typing import Any

import pytest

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

BOUNDS = {"min_lat": 41.0, "max_lat": 41.1, "min_lon": 29.0, "max_lon": 29.1}


def test_haversine_one_degree_latitude():
    assert haversine_m(41.0, 29.0, 42.0, 29.0) == pytest.approx(111_195, rel=1e-3)
    assert haversine_m(41.0, 29.0, 41.0, 29.0) == pytest.approx(0.0, abs=1e-6)


def test_first_number_skips_missing_and_invalid():
    assert first_number({"a": None, "b": "x", "c": "3.5"}, "a", "b", "c") == 3.5
    assert first_number({}, "a") is None


def test_bounds_checks():
    assert latlon_in_bounds(41.05, 29.05, BOUNDS)
    assert not latlon_in_bounds(41.2, 29.05, BOUNDS)
    assert not latlon_in_bounds("abc", 29.05, BOUNDS)
    assert polyline_in_bounds([[41.01, 29.01], [41.09, 29.09]], BOUNDS)
    assert not polyline_in_bounds([[41.01, 29.01], [41.2, 29.09]], BOUNDS)


def test_trim_polyline_drops_points_near_uav_but_keeps_last():
    poly = [[41.0, 29.0], [41.0001, 29.0], [41.01, 29.0], "bad"]
    out = trim_polyline_start(poly, 41.0, 29.0, radius_m=45.0)
    assert out == [[41.01, 29.0]]
    # İHA konumu yoksa sadece geçersiz noktalar ayıklanır
    assert len(trim_polyline_start(poly, None, None, 45.0)) == 3


def test_nearest_point():
    far = SimpleNamespace(enlem=41.09, boylam=29.09)
    near = SimpleNamespace(enlem=41.001, boylam=29.001)
    assert nearest_point(41.0, 29.0, [far, near]) is near
    assert nearest_point(41.0, 29.0, []) is None


def test_hss_threat_zone_id_with_margin():
    zones: list[dict[str, Any]] = [
        {"id": 1, "enlem": 41.05, "boylam": 29.05, "hssYaricap": 50},
        {"id": 2, "enlem": 41.0, "boylam": 29.0, "hssYaricap": 100},
        {"id": 3, "enlem": "bozuk"},
    ]
    # (41.0009, 29.0) ≈ 100 m uzakta: yarıçap 100 + tampon 10 içinde
    assert hss_threat_zone_id(41.0009, 29.0, zones, margin_m=10.0) == 2
    assert hss_threat_zone_id(41.03, 29.03, zones, margin_m=10.0) is None


def test_hss_zone_to_normalized_center_and_invalid():
    z = hss_zone_to_normalized({"enlem": 41.05, "boylam": 29.05, "hssYaricap": 100}, BOUNDS)
    assert z is not None
    assert z["x"] == pytest.approx(0.0, abs=1e-9)
    assert z["y"] == pytest.approx(0.0, abs=1e-9)
    assert 0.005 <= z["r"] <= 1.0
    assert hss_zone_to_normalized({"enlem": None}, BOUNDS) is None
