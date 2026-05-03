import json
import socket
from dataclasses import dataclass


@dataclass
class ControlCommand:
    yaw_cmd: int = 0
    pitch_cmd: int = 0


class ActuatorInterface:
    """
    Guvenli actuator katmani.
    dry_run modunda sadece log yazar, dis sisteme komut gondermez.
    """

    def __init__(self, logger, dry_run: bool = True) -> None:
        self.logger = logger
        self.dry_run = dry_run
        self._udp_addr = ("127.0.0.1", 14551)
        self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send_commands(self, yaw: int, pitch: int) -> None:
        payload = {"yaw": int(yaw), "pitch": int(pitch)}
        data = json.dumps(payload).encode("utf-8")
        self._udp_sock.sendto(data, self._udp_addr)
        self.logger.info("UDP ACTUATOR -> %s:%d %s", self._udp_addr[0], self._udp_addr[1], payload)

    def send(self, cmd: ControlCommand) -> None:
        if self.dry_run:
            self.logger.info(
                "MOCK ACTUATOR: Yaw %d, Pitch %d",
                cmd.yaw_cmd,
                cmd.pitch_cmd,
            )
            self.send_commands(cmd.yaw_cmd, cmd.pitch_cmd)
            return

        self.send_commands(cmd.yaw_cmd, cmd.pitch_cmd)
