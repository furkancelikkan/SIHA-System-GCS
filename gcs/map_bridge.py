"""Leaflet haritası (resources/map.html) ile QWebChannel köprüsü."""

import logging

from PySide6.QtCore import QObject, Signal, Slot


class MapBridge(QObject):
    telemetryChanged = Signal(float, float, float, str)
    hssChanged = Signal(str)
    geofenceChanged = Signal(float, float, float, float)
    waypointChanged = Signal(str)
    predictionOverlayChanged = Signal(str)
    dataFlowChanged = Signal(bool)
    logSignal = Signal(str)

    @Slot(str)
    def jsLog(self, message):
        msg = str(message)
        logging.getLogger("AquilaGCS").info("[Leaflet] %s", msg)
        self.logSignal.emit(msg)
