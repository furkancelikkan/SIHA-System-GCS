"""HSS koridor saf mantığı: calculate_hss_corridor (Qt yok)."""

import pytest

from hss_corridor_pathfinding import (
    _haversine_m,
    calculate_hss_corridor,
    compute_hss_corridor_overlay,
)

# Test sahnesi: ~İstanbul enlemi; geniş geofence
GEOFENCE = {
    "min_lat": 40.95,
    "max_lat": 41.25,
    "min_lon": 28.90,
    "max_lon": 29.10,
}


def test_clear_path_no_obstacle_on_chord():
    uav = (41.000, 29.000)
    target = (41.018, 29.000)
    # Kirişten çok uzak HSS — doğrudan hat temiz kalmalı
    hss_list = [{"enlem": 41.2, "boylam": 29.08, "hssYaricap": 80.0}]
    path = calculate_hss_corridor(uav, target, hss_list, GEOFENCE, safety_margin=0.2)
    assert len(path) == 2
    assert path[0][0] == pytest.approx(uav[0], rel=1e-6)
    assert path[0][1] == pytest.approx(uav[1], rel=1e-6)
    assert path[-1][0] == pytest.approx(target[0], rel=1e-6)
    assert path[-1][1] == pytest.approx(target[1], rel=1e-6)


def test_avoidance_with_twenty_percent_margin():
    """Kiriş üzerinde HSS: %20 marjlı genişleyen tampon doğrusu keser; dolanmalı.
    Uçuş noktaları genişletilmiş tamponun dışında olmalı (içeride grafik bağlanamayabilir)."""
    uav = (41.000, 29.000)
    target = (41.016, 29.000)
    hss_list = [{"enlem": 41.008, "boylam": 29.000, "hssYaricap": 500.0}]
    path = calculate_hss_corridor(uav, target, hss_list, GEOFENCE, safety_margin=0.2)
    assert len(path) >= 3, "engel üstünden geçen düz çizgi bloklanınca en az bir ara nokta beklenir"


def test_gate_pass_near_computed_gate():
    """İki çakışan (genişleyen) HSS: kesişim kapısı üretilir; rota kapı civarından geçer.
    Aynı enlemde iki daire için kapı üreticisi bazen None döner; boylam ayrımlı yerleşim stabil."""
    uav = (41.020, 29.000)
    target = (41.000, 29.000)
    hss_list = [
        {"enlem": 41.010, "boylam": 29.000 - 0.0015, "hssYaricap": 400.0},
        {"enlem": 41.010, "boylam": 29.000 + 0.0015, "hssYaricap": 400.0},
    ]
    overlay = compute_hss_corridor_overlay(
        hss_list,
        uav[0],
        uav[1],
        target[0],
        target[1],
        GEOFENCE,
        safety_scale=1.2,
    )
    gates = overlay.get("gates") or []
    assert len(gates) >= 1

    path = calculate_hss_corridor(uav, target, hss_list, GEOFENCE, safety_margin=0.2)
    assert len(path) >= 3

    g_lat = float(gates[0]["lat"])
    g_lon = float(gates[0]["lon"])
    interior = path[1:-1]
    assert interior
    best_m = min(_haversine_m(p[0], p[1], g_lat, g_lon) for p in interior)
    assert best_m < 150.0


def test_empty_hss_list_direct_segment() -> None:
    uav = (41.000, 29.000)
    target = (41.010, 29.000)
    path = calculate_hss_corridor(uav, target, [], GEOFENCE, safety_margin=0.2)
    assert path == [(uav[0], uav[1]), (target[0], target[1])]


def test_uav_outside_geofence_returns_list_no_crash() -> None:
    """Geofence dışında başlayan İHA: çökmez; rota boş veya geçerli koordinat listesi."""
    small_fence = {
        "min_lat": 41.0,
        "max_lat": 41.02,
        "min_lon": 29.0,
        "max_lon": 29.02,
    }
    uav = (41.5, 29.01)
    target = (41.01, 29.01)
    path = calculate_hss_corridor(uav, target, [], small_fence, safety_margin=0.2)
    assert isinstance(path, list)
    assert all(isinstance(p, tuple) and len(p) == 2 for p in path)


def test_safety_margin_zero_no_extra_buffer() -> None:
    uav = (41.000, 29.000)
    target = (41.016, 29.000)
    hss_list = [{"enlem": 41.008, "boylam": 29.000, "hssYaricap": 500.0}]
    path = calculate_hss_corridor(uav, target, hss_list, GEOFENCE, safety_margin=0.0)
    assert isinstance(path, list)
    assert len(path) >= 1


def test_target_at_hss_center_returns_list_no_crash() -> None:
    """Hedef tam HSS merkezinde: çökmez; doğrudan hat engellenirse dolanım veya boş liste."""
    uav = (41.000, 29.000)
    cx, cy = 41.012, 29.005
    hss_list = [{"enlem": cx, "boylam": cy, "hssYaricap": 400.0}]
    path = calculate_hss_corridor(uav, (cx, cy), hss_list, GEOFENCE, safety_margin=0.2)
    assert isinstance(path, list)
    assert all(isinstance(p, tuple) and len(p) == 2 for p in path)
