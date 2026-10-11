import math
import random
import threading
import time
from typing import Any

from pymavlink import mavutil

from state import SharedState


class MavlinkListener(threading.Thread):
    """
    MAVLink üzerinden salt okunur telemetri dinler; ana video döngüsünü bloklamaz.
    Bağlantı yoksa saniyede bir rastgele irtifa/hız ve örnek mod üretir (simülasyon).
    """

    _SIM_MODES = ("AUTO", "LOITER", "MANUAL", "RTL", "GUIDED")

    def __init__(
        self,
        shared_state: SharedState,
        stop_event: threading.Event,
        connection: str,
        simulation_mode: bool = False,
        baud: int = 57600,
        connect_timeout_sec: float = 5.0,
        reconnect_sec: float = 10.0,
        logger=None,
    ) -> None:
        super().__init__(name="MavlinkListener", daemon=True)
        self._shared_state = shared_state
        self._stop_event = stop_event
        self._connection = connection
        self._simulation_mode = simulation_mode
        self._baud = baud
        self._connect_timeout_sec = connect_timeout_sec
        self._reconnect_sec = reconnect_sec
        self._logger = logger

    def _log(self, level: str, msg: str, *args) -> None:
        if self._logger is None:
            return
        getattr(self._logger, level)(msg, *args)

    def _try_connect(self) -> Any:
        try:
            master = mavutil.mavlink_connection(self._connection, baud=self._baud)
            master.wait_heartbeat(timeout=self._connect_timeout_sec)
            self._log("info", "MAVLink listener: heartbeat alındı (%s)", self._connection)
            return master
        except Exception as exc:
            self._log(
                "warning",
                "MAVLink listener: bağlantı yok / zaman aşımı, simülasyon modu (%s)",
                exc,
            )
            return None

    def _handle_msg(self, msg) -> None:
        mtype = msg.get_type()
        if mtype == "HEARTBEAT":
            self._shared_state.update_telemetry(
                mode=mavutil.mode_string_v10(msg),
                armed=bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED),
            )
        elif mtype == "VFR_HUD":
            self._shared_state.update_telemetry(
                airspeed_mps=float(msg.airspeed),
                groundspeed_mps=float(msg.groundspeed),
                heading_deg=float(msg.heading),
            )
        elif mtype == "GLOBAL_POSITION_INT":
            # relative_alt: kalkış noktasına göre irtifa (doküman: "yere göre" yükseklik)
            self._shared_state.update_telemetry(
                lat=msg.lat / 1e7,
                lon=msg.lon / 1e7,
                alt_m=msg.relative_alt / 1000.0,
            )
        elif mtype == "ATTITUDE":
            self._shared_state.update_telemetry(
                roll_deg=math.degrees(msg.roll),
                pitch_deg=math.degrees(msg.pitch),
            )
        elif mtype == "SYS_STATUS":
            if msg.battery_remaining >= 0:  # -1: otopilot tahmin etmiyor
                self._shared_state.update_telemetry(battery_pct=float(msg.battery_remaining))
        elif mtype == "SYSTEM_TIME" and msg.time_unix_usec > 0:  # 0: GPS saati henüz yok
            self._shared_state.update_telemetry(gps_time_unix_ms=msg.time_unix_usec // 1000)

    def _emit_simulated(self) -> None:
        mode = random.choice(self._SIM_MODES)
        alt_m = round(random.uniform(80.0, 220.0), 1)
        airspeed_mps = round(random.uniform(12.0, 28.0), 1)
        self._shared_state.update_telemetry(
            mode=f"{mode} (SIM)",
            alt_m=alt_m,
            airspeed_mps=airspeed_mps,
            armed=None,
        )

    def run(self) -> None:
        self._log("info", "MAVLink listener thread başladı.")
        master: Any = None
        next_connect_mono = 0.0
        next_sim_mono = 0.0

        while not self._stop_event.is_set():
            try:
                now = time.monotonic()

                if self._simulation_mode:
                    if now >= next_sim_mono:
                        next_sim_mono = now + 1.0
                        self._emit_simulated()
                    self._stop_event.wait(timeout=0.05)
                    continue

                if master is None:
                    if now >= next_connect_mono:
                        next_connect_mono = now + self._reconnect_sec
                        master = self._try_connect()

                    if master is None:
                        if now >= next_sim_mono:
                            next_sim_mono = now + 1.0
                            self._emit_simulated()
                        self._stop_event.wait(timeout=0.05)
                        continue

                try:
                    msg = master.recv_match(
                        type=[
                            "HEARTBEAT",
                            "VFR_HUD",
                            "GLOBAL_POSITION_INT",
                            "ATTITUDE",
                            "SYS_STATUS",
                            "SYSTEM_TIME",
                        ],
                        blocking=True,
                        timeout=0.25,
                    )
                    if msg is not None:
                        self._handle_msg(msg)
                except Exception as exc:
                    self._log(
                        "warning", "MAVLink listener: okuma hatası, yeniden bağlanılacak: %s", exc
                    )
                    try:
                        master.close()
                    except Exception:
                        pass
                    master = None
                    next_connect_mono = time.monotonic() + min(2.0, self._reconnect_sec)

            except Exception as exc:
                if self._logger is not None:
                    self._logger.exception(
                        "MAVLink listener: beklenmeyen hata (dongu surer): %s", exc
                    )
                else:
                    self._log("warning", "MAVLink listener: beklenmeyen hata: %s", exc)
                self._stop_event.wait(timeout=0.15)

        if master is not None:
            try:
                master.close()
            except Exception:
                pass
        self._log("info", "MAVLink listener thread durdu.")
