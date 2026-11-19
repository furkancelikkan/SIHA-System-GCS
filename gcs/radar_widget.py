"""HSS radar görünümü (QPainter). Şu an ana pencereye eklenmiyor; ileride kullanım için."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget


class HssRadarWidget(QWidget):
    """HSS yasaklı bölge noktalarını normalize koordinatlarla çizer."""

    def __init__(self):
        super().__init__()
        self._zones = []
        self._boundary_padding = 16
        self._zoom_scale = 1.0
        self._zoom_min = 0.5
        self._zoom_max = 6.0
        self._zoom_step = 1.15
        self._flight_bounds = None
        self._track_history = []
        self._waypoints = []
        self._aircraft_state = {"lat": None, "lon": None, "heading": 0.0, "mode": ""}
        self.setMinimumHeight(220)

    def set_zones(self, zones):
        self._zones = zones or []
        self.update()

    def set_zoom_scale(self, zoom_scale):
        self._zoom_scale = max(self._zoom_min, min(self._zoom_max, float(zoom_scale)))
        self.update()

    def set_flight_bounds(self, bounds):
        self._flight_bounds = dict(bounds or {})
        self.update()

    def set_track_history(self, history_points):
        self._track_history = list(history_points or [])
        self.update()

    def set_waypoints(self, waypoints):
        self._waypoints = list(waypoints or [])
        self.update()

    def set_aircraft_state(self, lat, lon, heading, mode_text):
        self._aircraft_state = {
            "lat": lat,
            "lon": lon,
            "heading": float(heading or 0.0),
            "mode": str(mode_text or ""),
        }
        self.update()

    def _geo_to_pixel(self, lat, lon, boundary_rect):
        if not self._flight_bounds:
            return None
        b = self._flight_bounds
        try:
            lat = float(lat)
            lon = float(lon)
            min_lat = float(b["min_lat"])
            max_lat = float(b["max_lat"])
            min_lon = float(b["min_lon"])
            max_lon = float(b["max_lon"])
        except (TypeError, ValueError, KeyError):
            return None
        lat_span = max(1e-9, max_lat - min_lat)
        lon_span = max(1e-9, max_lon - min_lon)
        xn = ((lon - min_lon) / lon_span) * 2.0 - 1.0
        yn = ((lat - min_lat) / lat_span) * 2.0 - 1.0
        xn = max(-1.0, min(1.0, xn))
        yn = max(-1.0, min(1.0, yn))
        cx, cy = boundary_rect.center().x(), boundary_rect.center().y()
        half_w = (boundary_rect.width() * 0.5) * self._zoom_scale
        half_h = (boundary_rect.height() * 0.5) * self._zoom_scale
        px = cx + (xn * half_w)
        py = cy - (yn * half_h)
        return px, py

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta > 0:
            self.set_zoom_scale(self._zoom_scale * self._zoom_step)
        elif delta < 0:
            self.set_zoom_scale(self._zoom_scale / self._zoom_step)
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#102030"))

        boundary_rect = self.rect().adjusted(
            self._boundary_padding,
            self._boundary_padding,
            -self._boundary_padding,
            -self._boundary_padding,
        )
        cx, cy = boundary_rect.center().x(), boundary_rect.center().y()
        radius = min(boundary_rect.width(), boundary_rect.height()) * 0.5
        scaled_half_w = (boundary_rect.width() * 0.5) * self._zoom_scale
        scaled_half_h = (boundary_rect.height() * 0.5) * self._zoom_scale
        scaled_radius = radius * self._zoom_scale

        # Görsel yerine taktik katman: grid + geofence + rota + HSS
        grid_pen = QPen(QColor("#2f4564"))
        grid_pen.setWidth(1)
        painter.setPen(grid_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(boundary_rect.center(), int(radius * 0.9), int(radius * 0.9))
        painter.drawEllipse(boundary_rect.center(), int(radius * 0.6), int(radius * 0.6))
        painter.drawEllipse(boundary_rect.center(), int(radius * 0.3), int(radius * 0.3))
        painter.drawLine(int(cx - radius), int(cy), int(cx + radius), int(cy))
        painter.drawLine(int(cx), int(cy - radius), int(cx), int(cy + radius))
        # Daha okunaklı taktik alan için ek grid çizgileri
        for idx in range(1, 4):
            x = boundary_rect.left() + (boundary_rect.width() * idx) / 4.0
            y = boundary_rect.top() + (boundary_rect.height() * idx) / 4.0
            painter.drawLine(int(x), boundary_rect.top(), int(x), boundary_rect.bottom())
            painter.drawLine(boundary_rect.left(), int(y), boundary_rect.right(), int(y))

        painter.save()
        painter.setClipRect(boundary_rect)
        if len(self._track_history) >= 2:
            points = []
            for lat, lon in self._track_history:
                px_py = self._geo_to_pixel(lat, lon, boundary_rect)
                if px_py is not None:
                    points.append(px_py)
            if len(points) >= 2:
                painter.setPen(QPen(QColor("#b5179e"), 3))
                for idx in range(1, len(points)):
                    p1 = points[idx - 1]
                    p2 = points[idx]
                    painter.drawLine(int(p1[0]), int(p1[1]), int(p2[0]), int(p2[1]))
                p_end = points[-1]
                painter.setBrush(QBrush(QColor("#2dd4bf")))
                painter.setPen(QPen(QColor("#2dd4bf"), 1))
                painter.drawEllipse(int(p_end[0] - 4), int(p_end[1] - 4), 8, 8)

        waypoint_pixels = []
        for wp in self._waypoints:
            if not isinstance(wp, dict):
                continue
            px_py = self._geo_to_pixel(wp.get("lat"), wp.get("lon"), boundary_rect)
            if px_py is None:
                continue
            waypoint_pixels.append(px_py)
            wx, wy = px_py
            painter.setPen(QPen(QColor("#ffd166"), 2))
            painter.setBrush(QBrush(QColor(255, 209, 102, 70)))
            painter.drawEllipse(int(wx - 6), int(wy - 6), 12, 12)
            painter.drawText(int(wx + 8), int(wy - 8), "WP")

        if len(waypoint_pixels) >= 2:
            painter.setPen(QPen(QColor("#ffd166"), 2, Qt.DashLine))
            for idx in range(1, len(waypoint_pixels)):
                p1 = waypoint_pixels[idx - 1]
                p2 = waypoint_pixels[idx]
                painter.drawLine(int(p1[0]), int(p1[1]), int(p2[0]), int(p2[1]))

        for zone in self._zones:
            zx = float(zone.get("x", 0.0))
            zy = float(zone.get("y", 0.0))
            zr = float(zone.get("r", 0.04))
            px = cx + (max(-1.0, min(1.0, zx)) * scaled_half_w)
            py = cy - (max(-1.0, min(1.0, zy)) * scaled_half_h)
            pr = max(3.0, min(scaled_radius * 0.5, zr * scaled_radius))
            painter.setPen(QPen(QColor("#ff6b6b"), 1))
            painter.setBrush(QBrush(QColor(255, 0, 0, 80)))
            painter.drawEllipse(int(px - pr), int(py - pr), int(pr * 2), int(pr * 2))

        ac_lat = self._aircraft_state.get("lat")
        ac_lon = self._aircraft_state.get("lon")
        ac_px_py = self._geo_to_pixel(ac_lat, ac_lon, boundary_rect)
        if ac_px_py is not None:
            ax, ay = ac_px_py
            painter.setPen(QPen(QColor("#ff4d4f"), 2))
            painter.drawLine(int(ax - 8), int(ay), int(ax + 8), int(ay))
            painter.drawLine(int(ax), int(ay - 8), int(ax), int(ay + 8))
            if waypoint_pixels:
                twx, twy = waypoint_pixels[-1]
                painter.setPen(QPen(QColor("#90e0ef"), 2))
                painter.drawLine(int(ax), int(ay), int(twx), int(twy))
            mode = self._aircraft_state.get("mode", "")
            if mode:
                painter.setPen(QPen(QColor("#8ecae6"), 1))
                painter.setBrush(QBrush(QColor(20, 40, 70, 180)))
                painter.drawRoundedRect(int(ax + 10), int(ay - 18), 86, 18, 4, 4)
                painter.drawText(int(ax + 14), int(ay - 5), f"{mode}")
        painter.restore()

        painter.setPen(QPen(QColor("#ff4d4f"), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(boundary_rect)

        painter.setPen(QColor("#8ecae6"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
        painter.drawText(10, 20, "HSS RADAR")
        painter.drawText(10, 38, "Flight Area Boundary")
        painter.drawText(10, 56, f"Zoom: x{self._zoom_scale:.2f}")
        painter.drawText(10, self.height() - 10, f"Zones: {len(self._zones)}")
        if self._flight_bounds:
            b = self._flight_bounds
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(
                boundary_rect.left() + 4, boundary_rect.top() - 4, f"LAT {b['max_lat']:.6f}"
            )
            painter.drawText(
                boundary_rect.left() + 4, boundary_rect.bottom() + 14, f"LAT {b['min_lat']:.6f}"
            )
            painter.drawText(
                boundary_rect.left() + 4, boundary_rect.bottom() + 28, f"LON {b['min_lon']:.6f}"
            )
            painter.drawText(
                boundary_rect.right() - 120, boundary_rect.bottom() + 28, f"LON {b['max_lon']:.6f}"
            )
