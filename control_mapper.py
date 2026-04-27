from dataclasses import dataclass
from typing import Tuple


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def compute_normalized_error(
    target_cx: float,
    target_cy: float,
    frame_w: int,
    frame_h: int,
) -> Tuple[float, float]:
    """
    Hedef merkezini ekran merkezine gore normalize eder.
    Donus araligi: ex, ey -> [-1.0, 1.0]
    """
    if frame_w <= 0 or frame_h <= 0:
        return 0.0, 0.0

    frame_cx = frame_w / 2.0
    frame_cy = frame_h / 2.0

    ex = (target_cx - frame_cx) / frame_cx
    ey = (target_cy - frame_cy) / frame_cy
    return clamp(ex, -1.0, 1.0), clamp(ey, -1.0, 1.0)


@dataclass
class ProportionalController:
    kp_yaw: float = 80.0
    kp_pitch: float = 80.0
    max_cmd: int = 100

    def compute_commands(self, ex: float, ey: float) -> Tuple[int, int]:
        """
        ex (+): hedef sagda -> yaw(+)
        ey (+): hedef asagida -> pitch(-) ile yukari duzeltme
        """
        yaw = int(round(self.kp_yaw * ex))
        pitch = int(round(-self.kp_pitch * ey))
        yaw = int(clamp(yaw, -self.max_cmd, self.max_cmd))
        pitch = int(clamp(pitch, -self.max_cmd, self.max_cmd))
        return yaw, pitch
