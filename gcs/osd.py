"""FPV OSD and target HUD drawn on the video frame (OpenCV only; no Qt)."""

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


_TEXT = (240, 240, 240)  # BGR, white
_MUTED = (175, 170, 165)
_SHADOW = (10, 10, 10)
_STRIP = (16, 13, 11)
_LINE = (235, 235, 235)


def _text(img: Any, text: str, org: tuple[int, int], scale: float, color=_TEXT) -> None:
    """Thin text with a 1 px drop shadow (same thickness, so glyphs do not drift)."""
    x, y = org
    cv2.putText(img, text, (x + 1, y + 1), _FONT, scale, _SHADOW, 1, cv2.LINE_AA)
    cv2.putText(img, text, org, _FONT, scale, color, 1, cv2.LINE_AA)


def _strip(img: Any, y1: int, y2: int, alpha: float = 0.55) -> None:
    """Semi-transparent dark band across the full frame width."""
    h = img.shape[0]
    y1, y2 = max(0, y1), min(h, y2)
    if y2 <= y1:
        return
    roi = img[y1:y2]
    shade = roi.copy()
    shade[:] = _STRIP
    cv2.addWeighted(shade, alpha, roi, 1.0 - alpha, 0, dst=roi)


def _pair(img: Any, caption: str, value: str, x: int, y: int, right: bool = False) -> None:
    """``CAPTION value`` in one line; ``right`` aligns the pair's right edge to ``x``."""
    (cw, _), _ = cv2.getTextSize(caption, _FONT, 0.38, 1)
    (vw, _), _ = cv2.getTextSize(value, _FONT, 0.5, 1)
    x0 = x - (cw + 6 + vw) if right else x
    _text(img, caption, (x0, y), 0.38, _MUTED)
    _text(img, value, (x0 + cw + 6, y), 0.5)


def _attitude(img: Any, roll: float | None, pitch: float | None) -> None:
    """Horizon line and pitch ladder (every 10 deg) in thin white lines."""
    h, w = img.shape[:2]
    cx, cy = w / 2.0, h / 2.0
    if roll is None or pitch is None:
        return
    px_per_deg = h / 50.0
    r = -math.radians(roll)  # bank right -> horizon tilts the other way on screen
    ux, uy = math.cos(r), math.sin(r)  # along the horizon
    nx, ny = -uy, ux  # towards the ground

    def seg(offset_px: float, half_len: float, gap: float) -> None:
        ox, oy = cx + nx * offset_px, cy + ny * offset_px
        for sgn in (-1, 1):
            p1 = (int(ox + sgn * gap * ux), int(oy + sgn * gap * uy))
            p2 = (int(ox + sgn * half_len * ux), int(oy + sgn * half_len * uy))
            cv2.line(img, p1, p2, _LINE, 1, cv2.LINE_AA)

    horizon = pitch * px_per_deg
    seg(horizon, w * 0.22, w * 0.06)
    for step in (-20, -10, 10, 20):
        off = horizon - step * px_per_deg
        if abs(off) > h * 0.38:
            continue
        seg(off, w * 0.06, w * 0.03)
        lx = int(cx + nx * off + ux * (w * 0.06 + 6))
        ly = int(cy + ny * off + uy * (w * 0.06 + 6)) + 4
        _text(img, f"{abs(step)}", (lx, ly), 0.34)


def draw_fpv_osd(img: Any, telemetry: Mapping[str, Any]) -> None:
    """Thin telemetry over the video: corners plus attitude lines. ``--`` when unknown."""
    h, w = img.shape[:2]
    heading = first_number(telemetry, "iha_yonelme", "heading", "yaw")
    alt = first_number(telemetry, "iha_irtifa", "alt")
    spd = first_number(telemetry, "iha_hiz", "groundspeed")
    bat = first_number(telemetry, "iha_batarya", "battery")
    lat = first_number(telemetry, "iha_enlem", "lat", "enlem")
    lon = first_number(telemetry, "iha_boylam", "lon", "boylam")
    roll = first_number(telemetry, "iha_yatis", "roll")
    pitch = first_number(telemetry, "iha_dikilme", "pitch")

    _attitude(img, roll, pitch)

    # fixed aircraft reference: short wings + centre dot
    cx, cy = w // 2, h // 2
    cv2.line(img, (cx - 34, cy), (cx - 12, cy), _LINE, 2, cv2.LINE_AA)
    cv2.line(img, (cx + 12, cy), (cx + 34, cy), _LINE, 2, cv2.LINE_AA)
    cv2.circle(img, (cx, cy), 2, _LINE, -1, cv2.LINE_AA)

    pad = 12
    _strip(img, 0, 28)
    _pair(img, "ALT", _fmt(alt, ".1f", " m"), pad, 19)
    hdg_text = "---" if heading is None else f"{int(round(heading)) % 360:03d}"
    (tw, _), _ = cv2.getTextSize("HDG " + hdg_text, _FONT, 0.45, 1)
    _pair(img, "HDG", hdg_text, (w - tw) // 2, 19)
    _pair(img, "SPD", _fmt(spd, ".1f", " m/s"), w - pad, 19, right=True)

    _strip(img, h - 26, h)
    _pair(img, "BAT", _fmt(bat, ".0f", "%"), pad, h - 9)
    _pair(img, "POS", f"{_fmt(lat, '.6f')}, {_fmt(lon, '.6f')}", w - pad, h - 9, right=True)


def estimate_range_m(alt_m: float, cx: float, cy: float, frame_w: int, frame_h: int) -> int:
    """Kaba menzil tahmini (irtifa + merkezden sapma). Sadece gösterge amaçlı."""
    fcx, fcy = frame_w / 2.0, frame_h / 2.0
    offset_ratio = math.hypot(cx - fcx, cy - fcy) / max(1.0, math.hypot(fcx, fcy))
    horizontal_m = alt_m * offset_ratio * 2.2
    return int(max(1.0, math.hypot(alt_m, horizontal_m)))


def _brackets(img: Any, x1: int, y1: int, x2: int, y2: int, color, thickness: int) -> None:
    arm = max(8, min(x2 - x1, y2 - y1) // 4)
    for px, py, sx, sy in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)):
        cv2.line(img, (px, py), (px + sx * arm, py), color, thickness, cv2.LINE_AA)
        cv2.line(img, (px, py), (px, py + sy * arm), color, thickness, cv2.LINE_AA)


def draw_target_hud(img: Any, track: TrackResult, telemetry: Mapping[str, Any]) -> None:
    """Hedef köşe çerçevesi, merkeze çizgi ve kilit durumu (FSM rengine göre)."""
    d = track.detection
    if d is None:
        return
    h, w = img.shape[:2]
    color, thickness, banner = hud_style_for_state(track.display_state)
    cx, cy = (int(v) for v in d.center)
    frame_center = (w // 2, h // 2)

    _brackets(img, d.x1, d.y1, d.x2, d.y2, color, max(1, thickness - 1))
    cv2.line(img, frame_center, (cx, cy), color, 1, cv2.LINE_AA)
    cv2.circle(img, (cx, cy), 3, color, 1, cv2.LINE_AA)

    alt = first_number(telemetry, "iha_irtifa", "alt") or 0.0
    range_text = f"{estimate_range_m(alt, cx, cy, w, h)} m" if alt > 0 else "--- m"
    conf_percent = max(0, min(100, int(d.conf * 100)))
    label = f"{banner}  {conf_percent}%  RNG {range_text}"
    (tw, th), _ = cv2.getTextSize(label, _FONT, 0.42, 1)
    lx = max(4, min(w - tw - 14, d.x1))
    ly = d.y1 - 8 if d.y1 - th - 14 > 0 else d.y2 + th + 14
    roi = img[max(0, ly - th - 6) : ly + 5, lx : lx + tw + 12]
    shade = roi.copy()
    shade[:] = _STRIP
    cv2.addWeighted(shade, 0.7, roi, 0.3, 0, dst=roi)
    cv2.rectangle(img, (lx, ly - th - 6), (lx + 2, ly + 5), color, -1)
    _text(img, label, (lx + 8, ly), 0.42)
