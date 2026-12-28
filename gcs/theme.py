"""Colour and font tokens shared by the stylesheet, widgets and the video OSD."""

# Surfaces (graphite, low saturation)
BACKGROUND = "#0b0f14"
SURFACE = "#11161d"
SURFACE_RAISED = "#161c24"
SURFACE_SUNKEN = "#0d1218"
BORDER = "#1f2731"
BORDER_STRONG = "#2c3642"

# Text
TEXT_PRIMARY = "#d6dee6"
TEXT_SECONDARY = "#9aa6b2"
TEXT_MUTED = "#66727e"

# One accent + status colours
ACCENT = "#3fb8c4"
ACCENT_DIM = "#1d4a50"
OK = "#3ecf8e"
WARN = "#f5a524"
DANGER = "#f04438"
DANGER_DIM = "#3a1517"

UI_FAMILIES = ["Inter", "Segoe UI", "Helvetica Neue", "Arial"]
MONO_FAMILIES = ["JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono"]
FONT_UI_STACK = "'Inter', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif"
FONT_MONO_STACK = "'JetBrains Mono', 'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace"


def dot_style(color: str) -> str:
    """Stylesheet for an 8 px round status dot."""
    return f"background-color: {color}; border: none; border-radius: 4px;"
