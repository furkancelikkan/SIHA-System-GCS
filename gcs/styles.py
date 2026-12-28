"""Qt stylesheet for the GCS window.

Near-black background, one surface tone, 1 px borders, one accent colour for the
active item, and green / amber / red only for status. The UI font (Inter with
tabular figures) is set in code, see ``gcs.theme.ui_font``.
"""

from gcs.theme import (
    ACCENT,
    ACCENT_DIM,
    BACKGROUND,
    BORDER,
    BORDER_STRONG,
    DANGER,
    DANGER_DIM,
    FONT_MONO_STACK,
    OK,
    SURFACE,
    SURFACE_RAISED,
    SURFACE_SUNKEN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)

GCS_STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {BACKGROUND};
    color: {TEXT_PRIMARY};
    font-size: 13px;
}}
QToolTip {{
    background-color: {SURFACE_RAISED};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    padding: 4px 6px;
}}
QLabel {{ background: transparent; }}
QWidget#kvRow {{ background: transparent; }}
QLabel#tablePlaceholder {{ color: {TEXT_MUTED}; font-size: 12px; }}

/* ---------- top bar ---------- */
QFrame#headerBar {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QLabel#titleMain {{ font-size: 15px; font-weight: 600; color: {TEXT_PRIMARY}; }}
QLabel#titleSub {{ font-size: 11px; color: {TEXT_MUTED}; }}
QFrame#headerSep {{ background-color: {BORDER}; max-width: 1px; min-width: 1px; }}
QFrame#linkBadge {{
    border-radius: 6px;
    border: 1px solid {BORDER_STRONG};
    background-color: {SURFACE_SUNKEN};
}}
QLabel#connectionText {{ font-size: 12px; font-weight: 600; letter-spacing: 0.5px; }}
QLabel#headerCaption {{
    font-size: 11px; font-weight: 600; color: {TEXT_MUTED}; letter-spacing: 1px;
}}
QLabel#headerValue {{ font-size: 14px; font-weight: 600; color: {TEXT_PRIMARY}; }}
QLabel#clockLabel {{ font-size: 18px; font-weight: 600; color: {TEXT_PRIMARY}; }}
QLabel#serverClock {{ font-size: 11px; color: {TEXT_MUTED}; }}

/* ---------- cards ---------- */
QFrame#card {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QLabel#cardTitle {{
    font-size: 11px; font-weight: 600; color: {TEXT_MUTED}; letter-spacing: 1px;
}}
QFrame#readout {{
    background-color: {SURFACE_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#readoutCaption {{
    font-size: 11px; font-weight: 600; color: {TEXT_MUTED}; letter-spacing: 1px;
}}
QLabel#readoutValue {{ font-size: 30px; font-weight: 600; color: {TEXT_PRIMARY}; }}
QLabel#readoutUnit {{ font-size: 13px; color: {TEXT_MUTED}; padding-bottom: 5px; }}
QLabel#miniValue {{ font-size: 18px; font-weight: 600; color: {TEXT_PRIMARY}; }}
QLabel#kvCaption {{ font-size: 12px; color: {TEXT_SECONDARY}; }}
QLabel#kvValue, QLabel#statusLabel, QLabel#hssStatusLabel, QLabel#serverStatusLabel {{
    font-size: 13px; font-weight: 600; color: {TEXT_PRIMARY};
}}
QLabel#armState {{ font-size: 13px; font-weight: 600; color: {TEXT_SECONDARY}; }}
QLabel#armHint {{ font-size: 11px; color: {TEXT_MUTED}; }}

/* ---------- bars ---------- */
QProgressBar {{
    background-color: {SURFACE_SUNKEN};
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
}}
QProgressBar::chunk {{ background-color: {TEXT_SECONDARY}; border-radius: 2px; }}

/* ---------- buttons ---------- */
QPushButton {{
    background-color: {SURFACE_RAISED};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 13px;
    font-weight: 500;
}}
QPushButton:hover {{ background-color: #20252c; border-color: #3a404a; }}
QPushButton:pressed {{ background-color: {SURFACE_SUNKEN}; }}
QPushButton#accentButton {{
    background-color: {ACCENT};
    border-color: {ACCENT};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#accentButton:hover {{ background-color: #5a9cfd; }}
QPushButton#dangerButton {{
    background-color: transparent;
    border: 1px solid #5c2b2b;
    color: #f0a7a2;
}}
QPushButton#dangerButton:hover {{
    background-color: {DANGER_DIM};
    border-color: {DANGER};
    color: #ffd7d4;
}}
/* segmented controls: buttons sit in a sunken track, the checked one is raised */
QFrame#segTrack {{
    background-color: {SURFACE_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 7px;
}}
QPushButton#modeButton, QPushButton#altitudeButton, QPushButton#segButton {{
    background-color: transparent;
    color: {TEXT_SECONDARY};
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 6px 4px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#modeButton:hover, QPushButton#altitudeButton:hover, QPushButton#segButton:hover {{
    color: {TEXT_PRIMARY};
}}
QPushButton#modeButton:checked, QPushButton#altitudeButton:checked {{
    background-color: {ACCENT_DIM};
    color: #ffffff;
    border: 1px solid {ACCENT};
}}
QPushButton#armButton {{
    background-color: {SURFACE_RAISED};
    color: {TEXT_PRIMARY};
    border: 1px solid #4a3a3a;
    border-radius: 6px;
    padding: 12px;
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QPushButton#armButton:hover {{ border-color: {DANGER}; }}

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
    padding: 9px 16px;
    font-size: 13px;
    font-weight: 600;
}}
QTabBar::tab:selected {{ color: {TEXT_PRIMARY}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT_SECONDARY}; }}

/* ---------- video ---------- */
QLabel#videoView {{
    background-color: #050608;
    border: 1px solid {BORDER};
    border-radius: 6px;
    color: {TEXT_MUTED};
    font-size: 15px;
}}
QLabel#qrToast {{
    background-color: rgba(11, 13, 16, 230);
    color: {TEXT_PRIMARY};
    border: 1px solid {OK};
    border-radius: 6px;
    padding: 6px 10px;
    font-weight: 600;
}}

/* ---------- text / tables ---------- */
QTextEdit {{
    background-color: {SURFACE_SUNKEN};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER};
    border-radius: 6px;
    font-family: {FONT_MONO_STACK};
    font-size: 12px;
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
    font-size: 12px;
    selection-background-color: {ACCENT_DIM};
    selection-color: {TEXT_PRIMARY};
}}
QHeaderView::section {{
    background-color: {SURFACE};
    color: {TEXT_MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px;
    font-size: 11px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background-color: {SURFACE}; border: none; }}
QSplitter::handle {{ background-color: transparent; }}

/* ---------- scroll ---------- */
QScrollArea#rightScrollArea, QScrollArea#leftScrollArea {{
    border: none;
    background-color: transparent;
}}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; min-height: 28px; border-radius: 3px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ height: 0px; }}
"""

# Inline styles for state changes (colours live in one place).
ARM_DEFAULT_STYLE = ""
ARM_ARMED_STYLE = f"background-color: {DANGER}; color: #ffffff; border: 1px solid {DANGER};"
AI_DEFAULT_STYLE = ""
AI_ACTIVE_STYLE = f"background-color: {ACCENT_DIM}; color: #ffffff; border: 1px solid {ACCENT};"
HSS_NORMAL_STYLE = f"color: {TEXT_PRIMARY};"
HSS_DANGER_STYLE = f"color: {DANGER};"
MAP_ALARM_STYLE = f"border: 2px solid {DANGER}; border-radius: 6px;"
LINK_OK_STYLE = f"color: {OK};"
LINK_DOWN_STYLE = f"color: {DANGER};"
QR_ROW_HIGHLIGHT = "#15301f"
LOG_OK = OK
LOG_ERROR = DANGER
LOG_INFO = TEXT_PRIMARY
LOG_NAV = ACCENT
