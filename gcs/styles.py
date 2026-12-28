"""Qt stylesheet for the GCS window: graphite surfaces, one teal accent, status colours."""

from gcs.theme import (
    ACCENT,
    ACCENT_DIM,
    BACKGROUND,
    BORDER,
    BORDER_STRONG,
    DANGER,
    DANGER_DIM,
    FONT_MONO_STACK,
    FONT_UI_STACK,
    OK,
    SURFACE,
    SURFACE_RAISED,
    SURFACE_SUNKEN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    WARN,
)

GCS_STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {BACKGROUND};
    color: {TEXT_PRIMARY};
    font-family: {FONT_UI_STACK};
    font-size: 12px;
}}
QToolTip {{
    background-color: {SURFACE_RAISED};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    padding: 4px 6px;
}}

/* ---------- header ---------- */
QFrame#headerBar {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#headerBar QLabel {{ background: transparent; }}
QLabel#titleMain {{
    color: {TEXT_PRIMARY};
    font-size: 14px;
    font-weight: 700;
    letter-spacing: 1.5px;
}}
QLabel#titleSub {{
    color: {TEXT_MUTED};
    font-size: 10px;
    letter-spacing: 1px;
}}
QFrame#statusPill {{
    background-color: {SURFACE_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 13px;
}}
QFrame#statusPill QLabel {{ background: transparent; }}
QLabel#pillCaption {{
    color: {TEXT_MUTED};
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QLabel#pillValue, QLabel#statusLabel, QLabel#hssStatusLabel,
QLabel#serverStatusLabel, QLabel#connectionText {{
    color: {TEXT_PRIMARY};
    font-size: 11px;
    font-weight: 600;
}}
QLabel#clockLabel {{
    color: {TEXT_PRIMARY};
    font-family: {FONT_MONO_STACK};
    font-size: 15px;
    font-weight: 600;
}}
QLabel#serverClock {{
    color: {TEXT_SECONDARY};
    font-family: {FONT_MONO_STACK};
    font-size: 11px;
}}
QLabel#clockCaption {{
    color: {TEXT_MUTED};
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 1px;
}}

/* ---------- cards ---------- */
QFrame#card {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#card QLabel {{ background: transparent; }}
QFrame#card QWidget#kvRow {{ background: transparent; }}
QLabel#cardTitle {{
    color: {TEXT_MUTED};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.4px;
}}
QFrame#readout {{
    background-color: {SURFACE_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#readoutCaption {{
    color: {TEXT_MUTED};
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 1.2px;
}}
QLabel#readoutValue {{
    color: {TEXT_PRIMARY};
    font-family: {FONT_MONO_STACK};
    font-size: 22px;
    font-weight: 600;
}}
QLabel#readoutUnit {{
    color: {TEXT_SECONDARY};
    font-size: 11px;
    padding-bottom: 3px;
}}
QLabel#kvCaption {{
    color: {TEXT_MUTED};
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QLabel#kvValue {{
    color: {TEXT_PRIMARY};
    font-family: {FONT_MONO_STACK};
    font-size: 12px;
}}
QLabel#barCaption {{
    color: {TEXT_MUTED};
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
}}

/* ---------- progress bars (thin) ---------- */
QProgressBar {{
    background-color: {SURFACE_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 4px;
    min-height: 16px;
    max-height: 16px;
    text-align: center;
    color: {TEXT_PRIMARY};
    font-family: {FONT_MONO_STACK};
    font-size: 10px;
}}
QProgressBar::chunk {{
    background-color: {ACCENT_DIM};
    border-radius: 3px;
}}
QProgressBar#batteryBar::chunk {{ background-color: #1f4d39; }}

/* ---------- buttons ---------- */
QPushButton {{
    background-color: {SURFACE_RAISED};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 7px 10px;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.5px;
}}
QPushButton:hover {{
    background-color: #1c2430;
    border-color: #3a4654;
}}
QPushButton:pressed {{ background-color: {SURFACE_SUNKEN}; }}
QPushButton:disabled {{ color: {TEXT_MUTED}; border-color: {BORDER}; }}
QPushButton#accentButton {{
    background-color: {ACCENT_DIM};
    border-color: {ACCENT};
    color: #e6fbfd;
}}
QPushButton#accentButton:hover {{ background-color: #245a61; }}
QPushButton#dangerButton {{
    background-color: transparent;
    border: 1px solid #7a2a27;
    color: #f2a19a;
}}
QPushButton#dangerButton:hover {{
    background-color: {DANGER_DIM};
    border-color: {DANGER};
    color: #ffd6d2;
}}
QPushButton#modeButton, QPushButton#altitudeButton, QPushButton#segButton {{
    background-color: {SURFACE_SUNKEN};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 6px 4px;
    font-family: {FONT_MONO_STACK};
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#modeButton:hover, QPushButton#altitudeButton:hover, QPushButton#segButton:hover {{
    color: {TEXT_PRIMARY};
    border-color: {BORDER_STRONG};
}}
QPushButton#modeButton:checked, QPushButton#altitudeButton:checked {{
    background-color: {ACCENT_DIM};
    color: #e6fbfd;
    border: 1px solid {ACCENT};
}}
QPushButton#leftArmButton {{
    background-color: transparent;
    color: {WARN};
    border: 1px solid {WARN};
    border-radius: 6px;
    padding: 12px;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 2px;
}}
QPushButton#leftArmButton:hover {{ background-color: #2a2110; }}

/* ---------- tabs ---------- */
QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 8px;
    background-color: {SURFACE};
    top: -1px;
}}
QTabBar {{ background: transparent; }}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_MUTED};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 14px;
    margin-right: 2px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QTabBar::tab:selected {{
    color: {TEXT_PRIMARY};
    border-bottom: 2px solid {ACCENT};
}}
QTabBar::tab:hover:!selected {{ color: {TEXT_SECONDARY}; }}

/* ---------- video ---------- */
QLabel#videoView {{
    background-color: #06090c;
    border: 1px solid {BORDER};
    border-radius: 6px;
    color: {TEXT_MUTED};
    font-size: 13px;
    letter-spacing: 2px;
}}
QFrame#videoStatusBar {{
    background-color: {SURFACE_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QFrame#videoStatusBar QLabel {{
    background: transparent;
    color: {TEXT_SECONDARY};
    font-family: {FONT_MONO_STACK};
    font-size: 11px;
}}
QLabel#qrToast {{
    background-color: rgba(17, 22, 29, 235);
    color: {OK};
    border: 1px solid {OK};
    border-radius: 6px;
    padding: 6px 10px;
    font-family: {FONT_MONO_STACK};
    font-weight: 600;
}}

/* ---------- text / tables ---------- */
QTextEdit {{
    background-color: {SURFACE_SUNKEN};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER};
    border-radius: 6px;
    font-family: {FONT_MONO_STACK};
    font-size: 11px;
    selection-background-color: {ACCENT_DIM};
}}
QTextEdit#telemetryLogView {{ color: {TEXT_PRIMARY}; }}
QTableWidget {{
    background-color: {SURFACE_SUNKEN};
    alternate-background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 6px;
    gridline-color: {BORDER};
    color: {TEXT_PRIMARY};
    font-family: {FONT_MONO_STACK};
    font-size: 11px;
    selection-background-color: {ACCENT_DIM};
    selection-color: {TEXT_PRIMARY};
}}
QHeaderView::section {{
    background-color: {SURFACE};
    color: {TEXT_MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 5px 6px;
    font-family: {FONT_UI_STACK};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QTableCornerButton::section {{ background-color: {SURFACE}; border: none; }}

/* ---------- scroll ---------- */
QScrollArea#rightScrollArea, QScrollArea#leftScrollArea {{
    border: none;
    background-color: transparent;
}}
QScrollArea#rightScrollArea > QWidget > QWidget,
QScrollArea#leftScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_STRONG};
    min-height: 28px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical:hover {{ background: #3a4654; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ height: 0px; }}
"""

# Inline styles used by the window for state changes (kept here so colours live in one place).
ARM_DEFAULT_STYLE = ""
ARM_ARMED_STYLE = f"background-color: {DANGER}; color: #ffffff; border: 1px solid {DANGER};"
AI_DEFAULT_STYLE = ""
AI_ACTIVE_STYLE = f"background-color: {ACCENT_DIM}; color: #e6fbfd; border: 1px solid {ACCENT};"
HSS_NORMAL_STYLE = f"color: {TEXT_PRIMARY};"
HSS_DANGER_STYLE = f"color: {DANGER}; font-weight: 700;"
MAP_ALARM_STYLE = f"border: 2px solid {DANGER}; border-radius: 6px;"
QR_ROW_HIGHLIGHT = "#173a2c"
LOG_OK = OK
LOG_ERROR = DANGER
LOG_INFO = TEXT_PRIMARY
LOG_NAV = ACCENT
