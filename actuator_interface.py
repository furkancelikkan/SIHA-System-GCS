import json
import socket
from dataclasses import dataclass

import config


@dataclass
class ControlCommand:
    yaw_cmd: int = 0
    pitch_cmd: int = 0


class ActuatorInterface:
    """
    Yaw/pitch komutlarını UDP üzerinden (Unity SITL / gimbal) gönderen katman.

    ``dry_run=True`` iken hiçbir paket gönderilmez, yalnızca log yazılır.
    Aynı komut art arda gelirse tekrar gönderilmez.
    """

    def __init__(
        self,
        logger,
        dry_run: bool = True,
        addr: tuple[str, int] | None = None,
        max_cmd: int | None = None,
    ) -> None:
        self.logger = logger
        self.dry_run = dry_run
        self._udp_addr = addr if addr is not None else config.control_udp_addr()
        self._max_cmd = int(max_cmd if max_cmd is not None else config.GIMBAL_CMD_MAX)
        self._udp_sock: socket.socket | None = None
        self._last_sent: tuple[int, int] | None = None

    def _clamp(self, value: int) -> int:
        return int(max(-self._max_cmd, min(self._max_cmd, int(value))))

    def send(self, cmd: ControlCommand) -> bool:
        """Komutu gönderir. Paket gerçekten gönderildiyse True döner."""
        yaw = self._clamp(cmd.yaw_cmd)
        pitch = self._clamp(cmd.pitch_cmd)
        if self._last_sent == (yaw, pitch):
            return False
        self._last_sent = (yaw, pitch)

        if self.dry_run:
            self.logger.debug("DRY-RUN ACTUATOR (gönderilmedi): Yaw %d, Pitch %d", yaw, pitch)
            return False

        if self._udp_sock is None:
            self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        payload = json.dumps({"yaw": yaw, "pitch": pitch}).encode("utf-8")
        try:
            self._udp_sock.sendto(payload, self._udp_addr)
        except OSError as exc:
            self._last_sent = None  # bir sonraki karede tekrar denensin
            self.logger.warning("ACTUATOR UDP gönderilemedi (%s:%d): %s", *self._udp_addr, exc)
            return False
        return True

    def close(self) -> None:
        if self._udp_sock is not None:
            try:
                self._udp_sock.close()
            except OSError:
                pass
            self._udp_sock = None
