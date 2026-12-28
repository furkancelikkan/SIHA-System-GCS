"""Colour and font tokens shared by the stylesheet, widgets and the video OSD."""

from PySide6.QtGui import QFont

# Surfaces
BACKGROUND = "#0b0d10"
SURFACE = "#14171c"
SURFACE_RAISED = "#1a1e24"
SURFACE_SUNKEN = "#0f1216"
BORDER = "#22262e"
BORDER_STRONG = "#2e333c"

# Text
TEXT_PRIMARY = "#e6e9ed"
TEXT_SECONDARY = "#a3abb5"
TEXT_MUTED = "#6b7480"

# One accent (active item, critical value) + status colours (status only)
ACCENT = "#3d8bfd"
ACCENT_DIM = "#16294a"
OK = "#3fb950"
WARN = "#d29922"
DANGER = "#f85149"
DANGER_DIM = "#3b1618"

UI_FAMILIES = ["Inter", "Segoe UI", "Helvetica Neue", "Arial"]
MONO_FAMILIES = ["JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono"]
FONT_MONO_STACK = "'JetBrains Mono', 'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace"


def ui_font(pixel_size: int = 12, weight: QFont.Weight = QFont.Normal) -> QFont:
    """Inter with tabular figures, so changing numbers do not jitter."""
    font = QFont()
    font.setFamilies(UI_FAMILIES)
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    font.setFeature(QFont.Tag("tnum"), 1)
    return font


def dot_style(color: str) -> str:
    """Stylesheet for an 8 px round status dot."""
    return f"background-color: {color}; border: none; border-radius: 4px;"
