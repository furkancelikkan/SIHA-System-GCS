"""Vizör üzerine çizilen FPV OSD ve hedef HUD'u (yalnızca OpenCV; Qt gerekmez)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import cv2

from geo_utils import first_number
from main_logic import hud_style_for_state
from target_tracking import TrackResult

_FONT = cv2.FONT_HERSHEY_SIMPLEX
_COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def _fmt(value: float | None, fmt: str, suffix: str = "") -> str:
    return "--" + suffix if value is None else format(value, fmt) + suffix


def compass_strip(heading: float | None) -> str:
    if heading is None:
        return "| -- |"
    idx = int(((heading % 360.0) + 22.5) // 45.0) % 8
    return f"| {_COMPASS[(idx - 1) % 8]} | {_COMPASS[idx]} | {_COMPASS[(idx + 1) % 8]} |"


def draw_fpv_osd(img: Any, telemetry: Mapping[str, Any]) -> None:
    """Telemetriden gelen gerçek değerlerle OSD; veri yoksa ``--`` gösterir."""
    h, w = img.shape[:2]
    margin_x, margin_y = 40, 40
    scale, thickness, color = 0.5, 1, (0, 255, 0)
    line_h = 18

    def put(text: str, desired_x: int, y: int) -> None:
        (tw, _), _ = cv2.getTextSize(text, _FONT, scale, thickness)
        x = max(margin_x, min(desired_x, w - margin_x - tw))
        y = max(margin_y, min(y, h - margin_y))
        cv2.putText(img, text, (x, y), _FONT, scale, color, thickness, cv2.LINE_AA)

    def centered(text: str, y: int) -> None:
        (tw, _), _ = cv2.getTextSize(text, _FONT, scale, thickness)
        put(text, (w - tw) // 2, y)

    heading = first_number(telemetry, "iha_yonelme", "heading", "yaw")
    alt = first_number(telemetry, "iha_irtifa", "alt")
    spd = first_number(telemetry, "iha_hiz", "groundspeed")
    bat = first_number(telemetry, "iha_batarya", "battery")
    lat = first_number(telemetry, "iha_enlem", "lat", "enlem")
    lon = first_number(telemetry, "iha_boylam", "lon", "boylam")

    top = margin_y
    centered(compass_strip(heading), top)
    centered(f"HDG: {_fmt(heading % 360.0 if heading is not None else None, '.0f')}", top + line_h)
    put(f"ALT: {_fmt(alt, '.1f', ' m')}", margin_x, top)
    put(f"SPD: {_fmt(spd, '.1f', ' m/s')}", margin_x, top + line_h)

    bottom = h - margin_y
    put(f"BAT: {_fmt(bat, '.0f', ' %')}", margin_x, bottom - line_h)
    centered(f"LAT: {_fmt(lat, '.7f')}   LON: {_fmt(lon, '.7f')}", bottom)


def estimate_range_m(alt_m: float, cx: float, cy: float, frame_w: int, frame_h: int) -> int:
    """Kaba menzil tahmini (irtifa + merkezden sapma). Sadece gösterge amaçlı."""
    fcx, fcy = frame_w / 2.0, frame_h / 2.0
    offset_ratio = math.hypot(cx - fcx, cy - fcy) / max(1.0, math.hypot(fcx, fcy))
    horizontal_m = alt_m * offset_ratio * 2.2
    return int(max(1.0, math.hypot(alt_m, horizontal_m)))


def draw_target_hud(img: Any, track: TrackResult, telemetry: Mapping[str, Any]) -> None:
    """Hedef kutusu, merkeze çizgi ve kilit durumu (FSM rengine göre)."""
    d = track.detection
    if d is None:
        return
    h, w = img.shape[:2]
    color, thickness, banner = hud_style_for_state(track.display_state)
    cx, cy = (int(v) for v in d.center)
    frame_center = (w // 2, h // 2)

    cv2.rectangle(img, (d.x1, d.y1), (d.x2, d.y2), color, thickness)
    cv2.line(img, frame_center, (cx, cy), color, 1)
    cv2.line(img, (cx - 6, cy), (cx + 6, cy), color, 1)
    cv2.line(img, (cx, cy - 6), (cx, cy + 6), color, 1)
    cv2.circle(img, (cx, cy), 2, color, -1)

    alt = first_number(telemetry, "iha_irtifa", "alt") or 0.0
    range_text = f"RANGE: {estimate_range_m(alt, cx, cy, w, h)}m" if alt > 0 else "RANGE: ---m"
    conf_percent = max(0, min(100, int(d.conf * 100)))
    text_x = min(w - 190, d.x2 + 8)
    text_y = max(24, d.y1 - 10)
    for i, line in enumerate((f"TGT: {banner}", range_text, f"CONF: %{conf_percent}")):
        cv2.putText(img, line, (text_x, text_y + i * 16), _FONT, 0.45, color, 1, cv2.LINE_AA)
