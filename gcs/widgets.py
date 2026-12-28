"""Small presentation widgets for the GCS window (painting only, no flight logic).

The widgets keep the method names of the Qt widgets they replace
(``QLCDNumber.display``, ``QDial.value/setValue``) so the rest of the
window code can keep calling them unchanged.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gcs import theme


class ValueReadout(QFrame):
    """Caption + large monospaced value + unit. Drop-in for ``QLCDNumber.display``."""

    def __init__(self, caption: str, unit: str = "", placeholder: str = "--", parent=None):
        super().__init__(parent)
        self.setObjectName("readout")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        self._caption = QLabel(caption.upper())
        self._caption.setObjectName("readoutCaption")

        value_row = QHBoxLayout()
        value_row.setSpacing(4)
        value_row.setContentsMargins(0, 0, 0, 0)
        self._value = QLabel(placeholder)
        self._value.setObjectName("readoutValue")
        self._unit = QLabel(unit)
        self._unit.setObjectName("readoutUnit")
        value_row.addWidget(self._value, 0, Qt.AlignBottom)
        value_row.addWidget(self._unit, 0, Qt.AlignBottom)
        value_row.addStretch()

        layout.addWidget(self._caption)
        layout.addLayout(value_row)

    def display(self, value) -> None:  # noqa: ANN001 - mirrors QLCDNumber.display
        self._value.setText(str(value))

    def text(self) -> str:
        return self._value.text()

    # QProgressBar-style calls, so a readout can stand in for a bar.
    def setValue(self, value) -> None:  # noqa: ANN001, N802
        self.display(value)

    def setRange(self, _minimum: int, _maximum: int) -> None:  # noqa: N802
        """Readouts show the raw value; range is ignored."""


class CompassWidget(QWidget):
    """Painted heading rose. Mirrors the parts of ``QDial`` the window uses."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._minimum = 0
        self._maximum = 359
        self._value = 0
        self.setMinimumSize(150, 150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    # --- QDial-compatible API -------------------------------------------------
    def setRange(self, minimum: int, maximum: int) -> None:  # noqa: N802
        self._minimum, self._maximum = int(minimum), int(maximum)

    def setValue(self, value: int) -> None:  # noqa: N802
        span = self._maximum - self._minimum + 1
        self._value = self._minimum + (int(value) - self._minimum) % span
        self.update()

    def value(self) -> int:
        return self._value

    def setNotchesVisible(self, _visible: bool) -> None:  # noqa: N802
        """Kept for QDial compatibility; ticks are always drawn."""

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(170, 170)

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return width

    # --- painting -------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # noqa: N802
        side = min(self.width(), self.height()) - 8
        if side <= 20:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2.0, self.height() / 2.0)
        r = side / 2.0

        p.setPen(QPen(QColor(theme.BORDER_STRONG), 1.2))
        p.setBrush(QColor(theme.SURFACE_SUNKEN))
        p.drawEllipse(QPointF(0, 0), r, r)

        heading = float(self._value)
        # Rotating card: north points to the true north relative to aircraft nose (up).
        p.save()
        p.rotate(-heading)
        label_font = QFont()
        label_font.setFamilies(theme.UI_FAMILIES)
        label_font.setPixelSize(max(9, int(r * 0.15)))
        label_font.setWeight(QFont.DemiBold)
        p.setFont(label_font)
        for deg in range(0, 360, 10):
            major = deg % 30 == 0
            length = r * (0.13 if major else 0.07)
            color = QColor(theme.TEXT_PRIMARY if major else theme.TEXT_MUTED)
            p.setPen(QPen(color, 1.4 if major else 1.0))
            rad = math.radians(deg)
            sx, sy = math.sin(rad), -math.cos(rad)
            p.drawLine(
                QPointF(sx * (r - 3), sy * (r - 3)),
                QPointF(sx * (r - 3 - length), sy * (r - 3 - length)),
            )
            if deg % 90 == 0:
                text = {0: "N", 90: "E", 180: "S", 270: "W"}[deg]
                tr = r * 0.66
                p.save()
                p.translate(sx * tr, sy * tr)
                p.rotate(heading)
                p.setPen(QColor(theme.ACCENT if deg == 0 else theme.TEXT_PRIMARY))
                box = QRectF(-12, -9, 24, 18)
                p.drawText(box, Qt.AlignCenter, text)
                p.restore()
        p.restore()

        # Fixed lubber line + aircraft symbol
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        tri = QPainterPath()
        tri.moveTo(0, -r + 14)
        tri.lineTo(-6, -r + 2)
        tri.lineTo(6, -r + 2)
        tri.closeSubpath()
        p.drawPath(tri)

        p.setPen(QPen(QColor(theme.TEXT_PRIMARY), 1.6))
        s = r * 0.16
        p.drawLine(QPointF(0, -s), QPointF(0, s))
        p.drawLine(QPointF(-s, 0), QPointF(s, 0))
        p.drawLine(QPointF(-s * 0.45, s), QPointF(s * 0.45, s))

        p.end()


class StatusPill(QFrame):
    """Dot + caption + value, used in the header status strip.

    ``indicator`` is a plain QLabel so existing code that restyles it keeps working.
    """

    def __init__(
        self, caption: str, value_label: QLabel, indicator: QLabel | None = None, parent=None
    ):
        super().__init__(parent)
        self.setObjectName("statusPill")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 12, 4)
        layout.setSpacing(7)
        if indicator is not None:
            indicator.setFixedSize(8, 8)
            layout.addWidget(indicator, 0, Qt.AlignVCenter)
        cap = QLabel(caption.upper())
        cap.setObjectName("pillCaption")
        layout.addWidget(cap, 0, Qt.AlignVCenter)
        value_label.setObjectName(value_label.objectName() or "pillValue")
        layout.addWidget(value_label, 0, Qt.AlignVCenter)


class SectionCard(QFrame):
    """Flat panel with a small uppercase heading. Children go in ``body``."""

    def __init__(self, title: str, parent=None, spacing: int = 8):
        super().__init__(parent)
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 12)
        outer.setSpacing(8)
        heading = QLabel(title.upper())
        heading.setObjectName("cardTitle")
        outer.addWidget(heading)
        self.body = QVBoxLayout()
        self.body.setSpacing(spacing)
        self.body.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(self.body)


def kv_row(caption: str, value_label: QLabel) -> QWidget:
    """One "CAPTION ........ value" line; ``value_label`` stays owned by the caller."""
    row = QWidget()
    row.setObjectName("kvRow")
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 2, 0, 2)
    layout.setSpacing(6)
    cap = QLabel(caption)
    cap.setObjectName("kvCaption")
    value_label.setObjectName("kvValue")
    value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    layout.addWidget(cap)
    layout.addStretch()
    layout.addWidget(value_label)
    return row


class HoldButton(QPushButton):
    """Button that emits ``confirmed`` only after being held down for ``hold_ms``.

    Releasing early cancels. A fill bar shows the hold progress.
    """

    confirmed = Signal()

    def __init__(self, text: str, hold_ms: int = 1200, parent=None):
        super().__init__(text, parent)
        self._hold_ms = hold_ms
        self._progress = 0.0
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.pressed.connect(self._start)
        self.released.connect(self._cancel)

    def _start(self) -> None:
        self._clock.start()
        self._progress = 0.0
        self._timer.start()

    def _cancel(self) -> None:
        self._timer.stop()
        self._progress = 0.0
        self.update()

    def _tick(self) -> None:
        self._progress = min(1.0, self._clock.elapsed() / self._hold_ms)
        self.update()
        if self._progress >= 1.0:
            self._timer.stop()
            self._progress = 0.0
            self.setDown(False)
            self.confirmed.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._progress <= 0.0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        color = QColor(theme.TEXT_PRIMARY)
        color.setAlpha(40)
        p.setBrush(color)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        r.setWidth(r.width() * self._progress)
        p.drawRoundedRect(r, 6, 6)
        bar = QColor(theme.TEXT_PRIMARY)
        p.setBrush(bar)
        p.drawRect(QRectF(r.left(), r.bottom() - 2, r.width(), 2))
        p.end()


def mini_readout(caption: str, value_label: QLabel) -> QFrame:
    """Small caption-over-value tile; ``value_label`` stays owned by the caller."""
    tile = QFrame()
    tile.setObjectName("readout")
    layout = QVBoxLayout(tile)
    layout.setContentsMargins(10, 8, 10, 8)
    layout.setSpacing(2)
    cap = QLabel(caption.upper())
    cap.setObjectName("readoutCaption")
    value_label.setObjectName("miniValue")
    layout.addWidget(cap)
    layout.addWidget(value_label)
    return tile
