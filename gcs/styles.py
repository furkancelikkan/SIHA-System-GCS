"""AQUILA GCS koyu lacivert Qt stil sayfası."""

GCS_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0d1b2a;
    color: #e0e1dd;
    font-family: 'Segoe UI', 'Consolas', sans-serif;
}
QGroupBox {
    border: 1px solid #415a77;
    border-radius: 10px;
    background-color: #1b263b;
    margin-top: 12px;
    padding-top: 10px;
    font-size: 13px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px 0 4px;
    color: #e0e1dd;
}
QFrame#headerBar {
    background-color: #1b263b;
    border: 1px solid #415a77;
    border-radius: 12px;
}
QLabel#titleMain {
    color: #e0e1dd;
    font-size: 14px;
    font-weight: bold;
}
QLabel#titleSub {
    color: #fca311;
    font-size: 9px;
    letter-spacing: 1px;
}
QLabel#statusLabel {
    color: #8ecae6;
    font-size: 13px;
    font-weight: 600;
}
QLabel#hssStatusLabel {
    color: #8ecae6;
    font-size: 12px;
    font-weight: 700;
}
QLabel#clockLabel {
    color: #fca311;
    font-size: 14px;
    font-weight: bold;
}
QLabel#serverStatusLabel {
    color: #e0e1dd;
    font-size: 12px;
    font-weight: 700;
}
QLabel#serverIndicator {
    background-color: #d00000;
    border: 1px solid #ff6b6b;
    border-radius: 6px;
    min-width: 12px;
    max-width: 12px;
    min-height: 12px;
    max-height: 12px;
}
QLabel.metricLabel {
    color: #e0e1dd;
    font-size: 12px;
    font-weight: 600;
}
QProgressBar {
    border: 1px solid #415a77;
    border-radius: 8px;
    text-align: center;
    color: #e0e1dd;
    background-color: #0d1b2a;
    height: 20px;
    font-weight: bold;
}
QProgressBar::chunk {
    background-color: #fca311;
}
QLCDNumber {
    border: 1px solid #415a77;
    border-radius: 8px;
    background-color: #0d1b2a;
    color: #8ecae6;
}
QDial {
    background-color: #1b263b;
}
QTextEdit {
    background-color: #0d1b2a;
    color: #e0e1dd;
    border: 1px solid #415a77;
    border-radius: 10px;
    font-size: 13px;
}
QTextEdit#telemetryLogView {
    background-color: #020409;
    color: #ffffff;
    border: 1px solid #415a77;
    border-radius: 10px;
    font-family: Consolas, 'Courier New', monospace;
    font-size: 12px;
}
QPushButton {
    background-color: #415a77;
    color: #e0e1dd;
    border: none;
    border-radius: 10px;
    padding: 7px 9px;
    font-size: 11px;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #778da9;
    color: #ffffff;
}
QPushButton#dangerButton {
    background-color: #9d0208;
    color: #fff0f0;
}
QPushButton#dangerButton:hover {
    background-color: #d00000;
}
QPushButton#accentButton {
    background-color: #fca311;
    color: #102030;
}
QPushButton#accentButton:hover {
    background-color: #ffba42;
}
QPushButton#modeButton, QPushButton#altitudeButton {
    background-color: #25364f;
    color: #e0e1dd;
    border: 1px solid #415a77;
    border-radius: 8px;
    padding: 6px 8px;
    font-size: 11px;
    font-weight: 700;
}
QPushButton#modeButton:hover, QPushButton#altitudeButton:hover {
    background-color: #2f4564;
    border-color: #5d7ea8;
}
QPushButton#modeButton:checked, QPushButton#altitudeButton:checked {
    background-color: #00b4d8;
    color: #102030;
    border: 1px solid #4cc9f0;
}
QLabel#connectionText {
    color: #8ecae6;
    font-size: 12px;
    font-weight: 700;
}
QLabel#connectionIndicator {
    background-color: #d00000;
    border: 1px solid #ff6b6b;
    border-radius: 6px;
    min-width: 12px;
    max-width: 12px;
    min-height: 12px;
    max-height: 12px;
}
QScrollArea#rightScrollArea {
    border: none;
    background-color: transparent;
}
QTabWidget::pane {
    border: 1px solid #415a77;
    border-radius: 10px;
    background-color: #0d1b2a;
    margin-top: 4px;
}
QTabBar::tab {
    background: #1b263b;
    color: #8ecae6;
    border: 1px solid #415a77;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 7px 12px;
    margin-right: 4px;
    font-size: 12px;
    font-weight: 700;
}
QTabBar::tab:selected {
    background: #25364f;
    color: #00b4d8;
}
QTabBar::tab:hover:!selected {
    background: #23344d;
    color: #b7d4e8;
}
QLabel.dynamicData {
    color: #8ecae6;
    font-size: 12px;
    font-weight: 600;
    padding: 2px 0px;
}
QPushButton#leftArmButton {
    background-color: #fca311;
    color: #102030;
    border: 1px solid #ffba42;
    border-radius: 11px;
    padding: 14px 12px;
    font-size: 16px;
    font-weight: 800;
}
QPushButton#leftArmButton:hover {
    background-color: #ffba42;
}
QTableWidget#enemyTable {
    background-color: #102030;
    border: 1px solid #415a77;
    border-radius: 10px;
    gridline-color: #2f4564;
    color: #00d084;
    selection-background-color: #25364f;
    selection-color: #fca311;
}
QHeaderView::section {
    background-color: #1b263b;
    color: #fca311;
    border: none;
    border-bottom: 1px solid #415a77;
    padding: 5px;
    font-size: 11px;
    font-weight: 700;
}
QScrollBar:vertical {
    background: #102030;
    width: 12px;
    margin: 2px;
    border-radius: 6px;
}
QScrollBar::handle:vertical {
    background: #415a77;
    min-height: 28px;
    border-radius: 6px;
}
QScrollBar::handle:vertical:hover {
    background: #5d7ea8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
"""
