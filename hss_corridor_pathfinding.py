"""
HSS tabanlı güvenli uçuş koridoru: %20 güvenlik tamponu, daire üzeri düğümler,
kesişim kapıları, kNN grafik ve Dijkstra ile en kısa yol.
Koordinatlar yerel teğet düzlemde (metre) işlenir; çıktı WGS84 lat/lon.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Sequence
from typing import Any

R_EARTH = 6_371_000.0


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi * 0.5) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam * 0.5) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(1e-12, 1.0 - a)))
    return R_EARTH * c


def _latlon_to_xy(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    dy = (lat - lat0) * (math.pi / 180.0) * R_EARTH
    dx = (lon - lon0) * (math.pi / 180.0) * R_EARTH * max(0.2, math.cos(math.radians(lat0)))
    return dx, dy


def _xy_to_latlon(x: float, y: float, lat0: float, lon0: float) -> tuple[float, float]:
    lat = lat0 + (y / R_EARTH) * (180.0 / math.pi)
    cos_lat = max(0.2, math.cos(math.radians(lat0)))
    lon = lon0 + (x / (R_EARTH * cos_lat)) * (180.0 / math.pi)
    return lat, lon


def _dist_point_to_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    c1 = vx * wx + vy * wy
    if c1 <= 0.0:
        return math.hypot(px - ax, py - ay)
    c2 = vx * vx + vy * vy
    if c2 <= c1:
        return math.hypot(px - bx, py - by)
    t = c1 / c2
    qx, qy = ax + t * vx, ay + t * vy
    return math.hypot(px - qx, py - qy)


def _segment_clear(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    disks: Sequence[tuple[float, float, float]],
    clearance_m: float = 2.0,
) -> bool:
    """True if open segment stays outside all disks (expanded HSS)."""
    for cx, cy, rad in disks:
        r = max(0.0, rad - clearance_m)
        if _dist_point_to_segment(cx, cy, ax, ay, bx, by) < r:
            return False
    return True


def _circle_circle_intersections(
    x0: float, y0: float, r0: float, x1: float, y1: float, r1: float
) -> list[tuple[float, float]]:
    dx, dy = x1 - x0, y1 - y0
    d = math.hypot(dx, dy)
    if d < 1e-6:
        return []
    if d > r0 + r1 + 1e-3:
        return []
    if d < abs(r0 - r1) - 1e-3:
        return []
    a = (r0 * r0 - r1 * r1 + d * d) / (2.0 * d)
    h_sq = r0 * r0 - a * a
    if h_sq < -1e-3:
        return []
    h = math.sqrt(max(0.0, h_sq))
    xm = x0 + a * dx / d
    ym = y0 + a * dy / d
    rx = -dy * (h / d)
    ry = dx * (h / d)
    p1 = (xm + rx, ym + ry)
    p2 = (xm - rx, ym - ry)
    if math.hypot(p1[0] - p2[0], p1[1] - p2[1]) < 1e-3:
        return [p1]
    return [p1, p2]


def _inside_disk(px: float, py: float, cx: float, cy: float, r: float, eps: float = 0.5) -> bool:
    return math.hypot(px - cx, py - cy) < r - eps


def _short_arc_delta(t0: float, t1: float) -> float:
    d = t1 - t0
    while d > math.pi:
        d -= 2.0 * math.pi
    while d < -math.pi:
        d += 2.0 * math.pi
    return d


def _arc_on_circle_avoids_other_disks(
    cxi: float,
    cyi: float,
    ri: float,
    t0: float,
    t1: float,
    own_idx: int,
    disks_xy: Sequence[tuple[float, float, float]],
    samples: int = 14,
) -> bool:
    dtheta = _short_arc_delta(t0, t1)
    if abs(dtheta) < 1e-6:
        return True
    for s in range(1, samples):
        t = t0 + dtheta * (s / samples)
        px = cxi + ri * math.cos(t)
        py = cyi + ri * math.sin(t)
        for j, (cxj, cyj, rj) in enumerate(disks_xy):
            if j == own_idx:
                continue
            if _inside_disk(px, py, cxj, cyj, rj, eps=1.0):
                return False
    return True


def _gate_from_intersection_pair(
    p1: tuple[float, float],
    p2: tuple[float, float],
    disks: Sequence[tuple[float, float, float]],
) -> tuple[float, float] | None:
    """Kesişim kirişinin orta noktası; orta dik doğrultuda dışarı itilerek güvenli kapı."""
    mx = (p1[0] + p2[0]) * 0.5
    my = (p1[1] + p2[1]) * 0.5
    vx, vy = p2[0] - p1[0], p2[1] - p1[1]
    n = math.hypot(vx, vy)
    if n < 1e-6:
        return None
    px, py = -vy / n, vx / n
    step = 8.0
    for k in range(0, 80):
        t = k * step
        for sgn in (1.0, -1.0):
            gx, gy = mx + sgn * t * px, my + sgn * t * py
            ok = True
            for cx, cy, rad in disks:
                if _inside_disk(gx, gy, cx, cy, rad, eps=1.0):
                    ok = False
                    break
            if ok:
                return (gx, gy)
    return None


def _parse_zones(zones: Sequence[dict[str, Any]]) -> list[tuple[float, float, float, Any]]:
    out: list[tuple[float, float, float, Any]] = []
    for z in zones:
        try:
            lat = float(z.get("enlem", z.get("hssEnlem", z.get("lat", 0.0))))
            lon = float(z.get("boylam", z.get("hssBoylam", z.get("lon", 0.0))))
            r = float(z.get("hssYaricap", z.get("yaricap", z.get("radius", 0.0))))
        except (TypeError, ValueError):
            continue
        if r <= 0.0:
            continue
        out.append((lat, lon, r, z.get("id")))
    return out


def _dijkstra(
    n: int, adj: list[list[tuple[int, float]]], start: int, goal: int
) -> list[int] | None:
    dist = [math.inf] * n
    prev = [-1] * n
    dist[start] = 0.0
    pq: list[tuple[float, int]] = [(0.0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u] + 1e-9:
            continue
        if u == goal:
            break
        for v, w in adj[u]:
            nd = d + w
            if nd < dist[v]:
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if math.isinf(dist[goal]):
        return None
    path = [goal]
    while path[-1] != start:
        p = prev[path[-1]]
        if p < 0:
            return None
        path.append(p)
    path.reverse()
    return path


def _build_hss_corridor_overlay_dict(
    zones: Sequence[dict[str, Any]],
    uav_lat: float | None,
    uav_lon: float | None,
    target_lat: float | None,
    target_lon: float | None,
    flight_bounds: dict[str, float],
    safety_scale: float = 1.2,
    knn: int = 6,
) -> dict[str, Any]:
    """
    İç uygulama: hssOutlines, safeBuffers, graphEdges, pathWaypoints, gates, pathPolyline.
    """
    parsed = _parse_zones(zones)
    lat0 = (flight_bounds["min_lat"] + flight_bounds["max_lat"]) * 0.5
    lon0 = (flight_bounds["min_lon"] + flight_bounds["max_lon"]) * 0.5

    hss_outlines: list[dict[str, Any]] = []
    safe_buffers: list[dict[str, Any]] = []
    disks_xy: list[tuple[float, float, float]] = []

    for lat, lon, r_raw, zid in parsed:
        r_safe = r_raw * safety_scale
        cx, cy = _latlon_to_xy(lat, lon, lat0, lon0)
        disks_xy.append((cx, cy, r_safe))
        hss_outlines.append({"lat": lat, "lon": lon, "radius": r_raw, "id": zid})
        safe_buffers.append({"lat": lat, "lon": lon, "radius": r_safe, "id": zid})

    graph_edges_ll: list[list[list[float]]] = []
    path_wps: list[dict[str, Any]] = []
    gates_ll: list[dict[str, float]] = []

    if not disks_xy:
        direct_ll: list[list[float]] = []
        if (
            uav_lat is not None
            and uav_lon is not None
            and target_lat is not None
            and target_lon is not None
        ):
            direct_ll = [
                [float(uav_lat), float(uav_lon)],
                [float(target_lat), float(target_lon)],
            ]
        return {
            "hssOutlines": hss_outlines,
            "safeBuffers": safe_buffers,
            "graphEdges": graph_edges_ll,
            "pathWaypoints": path_wps,
            "gates": gates_ll,
            "pathPolyline": direct_ll,
        }

    nodes_xy: list[tuple[float, float]] = []
    nodes_meta: list[tuple[Any, ...]] = []
    for i, (cxi, cyi, ri) in enumerate(disks_xy):
        for k in range(8):
            theta = k * (math.pi / 4.0)
            px = cxi + ri * math.cos(theta)
            py = cyi + ri * math.sin(theta)
            blocked = False
            for j, (cxj, cyj, rj) in enumerate(disks_xy):
                if j == i:
                    continue
                if _inside_disk(px, py, cxj, cyj, rj, eps=0.5):
                    blocked = True
                    break
            if blocked:
                continue
            lat_n, lon_n = _xy_to_latlon(px, py, lat0, lon0)
            if not (
                flight_bounds["min_lat"] <= lat_n <= flight_bounds["max_lat"]
                and flight_bounds["min_lon"] <= lon_n <= flight_bounds["max_lon"]
            ):
                continue
            nodes_xy.append((px, py))
            nodes_meta.append(("b", i, theta))

    n_disks = len(disks_xy)
    for i in range(n_disks):
        for j in range(i + 1, n_disks):
            cxi, cyi, ri = disks_xy[i]
            cxj, cyj, rj = disks_xy[j]
            pts = _circle_circle_intersections(cxi, cyi, ri, cxj, cyj, rj)
            if len(pts) != 2:
                continue
            gate = _gate_from_intersection_pair(pts[0], pts[1], disks_xy)
            if gate is None:
                continue
            gx, gy = gate
            lat_g, lon_g = _xy_to_latlon(gx, gy, lat0, lon0)
            if not (
                flight_bounds["min_lat"] <= lat_g <= flight_bounds["max_lat"]
                and flight_bounds["min_lon"] <= lon_g <= flight_bounds["max_lon"]
            ):
                continue
            gates_ll.append({"lat": lat_g, "lon": lon_g})
            nodes_xy.append((gx, gy))
            nodes_meta.append(("g", i, j))

    if not nodes_xy:
        return {
            "hssOutlines": hss_outlines,
            "safeBuffers": safe_buffers,
            "graphEdges": graph_edges_ll,
            "pathWaypoints": path_wps,
            "gates": gates_ll,
            "pathPolyline": [],
        }

    n = len(nodes_xy)
    coords = nodes_xy

    def edge_weight(a: int, b: int) -> float:
        ax, ay = coords[a]
        bx, by = coords[b]
        return math.hypot(bx - ax, by - ay)

    adj: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    pair_seen = set()
    for i in range(n):
        dists = []
        for j in range(n):
            if i == j:
                continue
            dists.append((edge_weight(i, j), j))
        dists.sort(key=lambda t: t[0])
        for _, j in dists[: min(knn, len(dists))]:
            a, b = (i, j) if i < j else (j, i)
            if (a, b) in pair_seen:
                continue
            ax, ay = coords[i]
            bx, by = coords[j]
            if _segment_clear(ax, ay, bx, by, disks_xy, clearance_m=2.0):
                pair_seen.add((a, b))
                w = edge_weight(i, j)
                adj[i].append((j, w))
                adj[j].append((i, w))
                la, loa = _xy_to_latlon(ax, ay, lat0, lon0)
                lb, lob = _xy_to_latlon(bx, by, lat0, lon0)
                graph_edges_ll.append([[la, loa], [lb, lob]])

    n_circles = len(disks_xy)
    for ci in range(n_circles):
        cxi, cyi, ri = disks_xy[ci]
        on_ring = [idx for idx, m in enumerate(nodes_meta) if m[0] == "b" and m[1] == ci]
        if len(on_ring) < 2:
            continue
        on_ring.sort(key=lambda idx: float(nodes_meta[idx][2]))
        ring_ext = on_ring + [on_ring[0]]
        for u, v in zip(ring_ext[:-1], ring_ext[1:], strict=False):
            t0 = float(nodes_meta[u][2])
            t1 = float(nodes_meta[v][2])
            if not _arc_on_circle_avoids_other_disks(cxi, cyi, ri, t0, t1, ci, disks_xy):
                continue
            a, b = (u, v) if u < v else (v, u)
            if (a, b) in pair_seen:
                continue
            dtheta = abs(_short_arc_delta(t0, t1))
            w_arc = ri * dtheta
            pair_seen.add((a, b))
            adj[u].append((v, w_arc))
            adj[v].append((u, w_arc))
            ax, ay = coords[u]
            bx, by = coords[v]
            la, loa = _xy_to_latlon(ax, ay, lat0, lon0)
            lb, lob = _xy_to_latlon(bx, by, lat0, lon0)
            graph_edges_ll.append([[la, loa], [lb, lob]])

    if uav_lat is None or uav_lon is None or target_lat is None or target_lon is None:
        return {
            "hssOutlines": hss_outlines,
            "safeBuffers": safe_buffers,
            "graphEdges": graph_edges_ll,
            "pathWaypoints": path_wps,
            "gates": gates_ll,
            "pathPolyline": [],
        }

    sx, sy = _latlon_to_xy(float(uav_lat), float(uav_lon), lat0, lon0)
    tx, ty = _latlon_to_xy(float(target_lat), float(target_lon), lat0, lon0)

    if _segment_clear(sx, sy, tx, ty, disks_xy, clearance_m=2.0):
        return {
            "hssOutlines": hss_outlines,
            "safeBuffers": safe_buffers,
            "graphEdges": graph_edges_ll,
            "pathWaypoints": [],
            "gates": gates_ll,
            "pathPolyline": [
                [float(uav_lat), float(uav_lon)],
                [float(target_lat), float(target_lon)],
            ],
        }

    def nearest_valid_connection(
        px: float, py: float, forbid_idx: int | None = None
    ) -> list[tuple[int, float]]:
        order = sorted(
            range(n), key=lambda idx: math.hypot(coords[idx][0] - px, coords[idx][1] - py)
        )
        out_list: list[tuple[int, float]] = []
        for idx in order[: min(24, n)]:
            if idx == forbid_idx:
                continue
            qx, qy = coords[idx]
            if _segment_clear(px, py, qx, qy, disks_xy, clearance_m=2.0):
                out_list.append((idx, math.hypot(qx - px, qy - py)))
            if len(out_list) >= 12:
                break
        return out_list

    start_links = nearest_valid_connection(sx, sy)
    goal_links = nearest_valid_connection(tx, ty)
    if not start_links or not goal_links:
        return {
            "hssOutlines": hss_outlines,
            "safeBuffers": safe_buffers,
            "graphEdges": graph_edges_ll,
            "pathWaypoints": path_wps,
            "gates": gates_ll,
            "pathPolyline": [],
        }

    sn = n
    gn = n + 1
    big_adj = [list(row) for row in adj] + [[], []]
    for idx, w in start_links:
        big_adj[sn].append((idx, w))
        big_adj[idx].append((sn, w))
    for idx, w in goal_links:
        big_adj[gn].append((idx, w))
        big_adj[idx].append((gn, w))

    path_idx = _dijkstra(n + 2, big_adj, sn, gn)
    if path_idx is None:
        return {
            "hssOutlines": hss_outlines,
            "safeBuffers": safe_buffers,
            "graphEdges": graph_edges_ll,
            "pathWaypoints": path_wps,
            "gates": gates_ll,
            "pathPolyline": [],
        }

    seq = []
    for p in path_idx:
        if p == sn:
            seq.append((float(uav_lat), float(uav_lon)))
        elif p == gn:
            seq.append((float(target_lat), float(target_lon)))
        else:
            seq.append(_xy_to_latlon(coords[p][0], coords[p][1], lat0, lon0))

    dedup: list[tuple[float, float]] = []
    for la, lo in seq:
        if dedup and _haversine_m(dedup[-1][0], dedup[-1][1], la, lo) < 3.0:
            dedup[-1] = (la, lo)
        else:
            dedup.append((la, lo))

    wp_i = 0
    for idx, (la, lo) in enumerate(dedup):
        if idx == 0 or idx == len(dedup) - 1:
            continue
        wp_i += 1
        path_wps.append({"lat": la, "lon": lo, "name": f"WP{wp_i}"})

    path_ll = [[p[0], p[1]] for p in dedup]

    return {
        "hssOutlines": hss_outlines,
        "safeBuffers": safe_buffers,
        "graphEdges": graph_edges_ll,
        "pathWaypoints": path_wps,
        "gates": gates_ll,
        "pathPolyline": path_ll,
    }


def compute_hss_corridor_overlay(
    zones: Sequence[dict[str, Any]],
    uav_lat: float | None,
    uav_lon: float | None,
    target_lat: float | None,
    target_lon: float | None,
    flight_bounds: dict[str, float],
    safety_scale: float = 1.2,
    knn: int = 6,
) -> dict[str, Any]:
    """Harita / tahmin katmanı: GUI bu sarmalayıcıyı kullanır (geriye dönük uyumluluk)."""
    return _build_hss_corridor_overlay_dict(
        zones, uav_lat, uav_lon, target_lat, target_lon, flight_bounds, safety_scale, knn
    )


def calculate_hss_corridor(
    uav_pos: tuple[float, float],
    target_pos: tuple[float, float],
    hss_list: Sequence[dict[str, Any]],
    geofence: dict[str, float],
    safety_margin: float = 0.2,
    knn: int = 6,
) -> list[tuple[float, float]]:
    """
    Saf Python giriş noktası: Qt/Signal yok. Tampon = yaricap * (1 + safety_margin); örn. 0.2 => yüzde 20 ek tampon.
    Çıktı yalnızca (lat, lon) poly çizgisi; rota yoksa [].
    """
    u_lat, u_lon = float(uav_pos[0]), float(uav_pos[1])
    t_lat, t_lon = float(target_pos[0]), float(target_pos[1])
    safety_scale = 1.0 + float(safety_margin)
    result = _build_hss_corridor_overlay_dict(
        hss_list,
        u_lat,
        u_lon,
        t_lat,
        t_lon,
        geofence,
        safety_scale=safety_scale,
        knn=knn,
    )
    poly = result.get("pathPolyline") or []
    out: list[tuple[float, float]] = []
    for p in poly:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            try:
                out.append((float(p[0]), float(p[1])))
            except (TypeError, ValueError):
                continue
    return out
