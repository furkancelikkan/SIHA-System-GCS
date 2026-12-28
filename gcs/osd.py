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


_TEXT = (240, 236, 230)  # BGR, near-white
_MUTED = (170, 160, 150)
_SHADOW = (12, 10, 8)
_PANEL = (24, 20, 16)


def _text(
    img: Any, text: str, org: tuple[int, int], scale: float, color=_TEXT, bold: bool = False
) -> None:
    """Text with a 1 px drop shadow so it stays readable on sky and ground.

    The shadow uses the same thickness as the text: Hershey glyph advance grows with
    thickness, so a thicker outline would drift away from the text.
    """
    thickness = 2 if bold else 1
    x, y = org
    cv2.putText(img, text, (x + 1, y + 1), _FONT, scale, _SHADOW, thickness, cv2.LINE_AA)
    cv2.putText(img, text, org, _FONT, scale, color, thickness, cv2.LINE_AA)


def _panel(img: Any, x1: int, y1: int, x2: int, y2: int, alpha: float = 0.55) -> None:
    h, w = img.shape[:2]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    if x2 <= x1 or y2 <= y1:
        return
    roi = img[y1:y2, x1:x2]
    shade = roi.copy()
    shade[:] = _PANEL
    cv2.addWeighted(shade, alpha, roi, 1.0 - alpha, 0, dst=roi)
    cv2.rectangle(img, (x1, y1), (x2 - 1, y2 - 1), (70, 62, 54), 1, cv2.LINE_AA)


def _heading_tape(img: Any, heading: float | None, cx: int, top: int, width: int) -> None:
    half = width // 2
    _panel(img, cx - half, top, cx + half, top + 30, alpha=0.45)
    if heading is not None:
        hdg = heading % 360.0
        px_per_deg = width / 90.0  # 90 degrees visible
        start = int(math.floor(hdg - 45))
        for deg in range(start, start + 92):
            if deg % 5:
                continue
            x = int(cx + (deg - hdg) * px_per_deg)
            if x < cx - half + 2 or x > cx + half - 2:
                continue
            d = deg % 360
            if d % 30 == 0:
                cv2.line(img, (x, top + 20), (x, top + 29), _TEXT, 1, cv2.LINE_AA)
                label = {0: "N", 90: "E", 180: "S", 270: "W"}.get(d, f"{d // 10:02d}")
                (tw, _), _ = cv2.getTextSize(label, _FONT, 0.4, 1)
                _text(img, label, (x - tw // 2, top + 15), 0.4, _TEXT if d % 90 else (196, 184, 63))
            else:
                cv2.line(img, (x, top + 25), (x, top + 29), _MUTED, 1, cv2.LINE_AA)
    # fixed index + value box
    cv2.line(img, (cx, top + 30), (cx, top + 38), (196, 184, 63), 2, cv2.LINE_AA)
    label = "---" if heading is None else f"{int(round(heading)) % 360:03d}"
    (tw, th), _ = cv2.getTextSize(label, _FONT, 0.5, 1)
    _panel(img, cx - tw // 2 - 7, top + 40, cx + tw // 2 + 7, top + 40 + th + 10, alpha=0.7)
    _text(img, label, (cx - tw // 2, top + 40 + th + 5), 0.5)


def _side_box(
    img: Any, caption: str, value: str, unit: str, x: int, y: int, align_right: bool
) -> None:
    (vw, vh), _ = cv2.getTextSize(value, _FONT, 0.62, 1)
    (uw, _), _ = cv2.getTextSize(unit, _FONT, 0.38, 1)
    box_w = max(86, vw + uw + 22)
    x1 = x - box_w if align_right else x
    _panel(img, x1, y - 22, x1 + box_w, y + 20, alpha=0.55)
    _text(img, caption, (x1 + 8, y - 8), 0.34, _MUTED)
    _text(img, value, (x1 + 8, y + 13), 0.62)
    _text(img, unit, (x1 + 12 + vw, y + 13), 0.38, _MUTED)


def draw_fpv_osd(img: Any, telemetry: Mapping[str, Any]) -> None:
    """Telemetriden gelen gerçek değerlerle OSD; veri yoksa ``--`` gösterir."""
    h, w = img.shape[:2]
    heading = first_number(telemetry, "iha_yonelme", "heading", "yaw")
    alt = first_number(telemetry, "iha_irtifa", "alt")
    spd = first_number(telemetry, "iha_hiz", "groundspeed")
    bat = first_number(telemetry, "iha_batarya", "battery")
    lat = first_number(telemetry, "iha_enlem", "lat", "enlem")
    lon = first_number(telemetry, "iha_boylam", "lon", "boylam")

    cx, cy = w // 2, h // 2
    _heading_tape(img, heading, cx, 14, min(360, int(w * 0.5)))

    mid = cy
    _side_box(img, "ALT", _fmt(alt, ".1f"), "m", 18, mid, align_right=False)
    _side_box(img, "GS", _fmt(spd, ".1f"), "m/s", w - 18, mid, align_right=True)

    # centre reticle (gapped cross)
    g, L = 6, 16
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        cv2.line(img, (cx + dx * g, cy + dy * g), (cx + dx * L, cy + dy * L), _TEXT, 1, cv2.LINE_AA)

    # bottom strip
    bottom = h - 14
    _panel(img, 0, bottom - 20, w, h, alpha=0.5)
    _text(img, f"BAT {_fmt(bat, '.0f', '%')}", (14, bottom - 2), 0.42)
    pos = f"{_fmt(lat, '.6f')}  {_fmt(lon, '.6f')}"
    (tw, _), _ = cv2.getTextSize(pos, _FONT, 0.42, 1)
    _text(img, pos, (w - tw - 14, bottom - 2), 0.42, _MUTED)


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
    _panel(img, lx, ly - th - 6, lx + tw + 12, ly + 5, alpha=0.7)
    cv2.rectangle(img, (lx, ly - th - 6), (lx + 3, ly + 5), color, -1)
    _text(img, label, (lx + 8, ly), 0.42)
