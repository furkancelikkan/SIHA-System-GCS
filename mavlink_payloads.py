"""
MAVLink GUIDED / pozisyon komutları için saf yardımcılar (Qt yok).
Testler ve gui_main aynı type_mask / ölçekleme kurallarını paylaşır.
"""

from __future__ import annotations

import time
from typing import Any

from pymavlink import mavutil


def position_target_type_mask_lat_lon_alt_only() -> int:
    """Sadece lat/lon/alt kullanılır; hız/ivme/yaw yok sayılır (gui_main ile aynı)."""
    m = mavutil.mavlink
    return (
        m.POSITION_TARGET_TYPEMASK_VX_IGNORE
        | m.POSITION_TARGET_TYPEMASK_VY_IGNORE
        | m.POSITION_TARGET_TYPEMASK_VZ_IGNORE
        | m.POSITION_TARGET_TYPEMASK_AX_IGNORE
        | m.POSITION_TARGET_TYPEMASK_AY_IGNORE
        | m.POSITION_TARGET_TYPEMASK_AZ_IGNORE
        | m.POSITION_TARGET_TYPEMASK_YAW_IGNORE
        | m.POSITION_TARGET_TYPEMASK_YAW_RATE_IGNORE
        | m.POSITION_TARGET_TYPEMASK_FORCE_SET
    )


def set_position_target_global_int_send(
    master: Any,
    lat: float,
    lon: float,
    alt_m: float,
    time_boot_ms: int | None = None,
) -> tuple[Any, ...]:
    """
    set_position_target_global_int_send çağrısını yapar ve gönderilen argüman demetini döndürür (test için).
    """
    m = mavutil.mavlink
    if time_boot_ms is None:
        time_boot_ms = int(time.monotonic() * 1000) % 2_147_000_000
    type_mask = position_target_type_mask_lat_lon_alt_only()
    args = (
        time_boot_ms,
        master.target_system,
        master.target_component,
        m.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
        type_mask,
        int(round(float(lat) * 1.0e7)),
        int(round(float(lon) * 1.0e7)),
        float(alt_m),
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    )
    master.mav.set_position_target_global_int_send(*args)
    return args


def command_long_arm_disarm_send(master: Any, armed: bool) -> tuple[Any, ...]:
    """MAV_CMD_COMPONENT_ARM_DISARM — gui_main.toggle_arm ile aynı parametreler."""
    m = mavutil.mavlink
    args = (
        master.target_system,
        master.target_component,
        m.MAV_CMD_COMPONENT_ARM_DISARM,
        0,
        (1 if armed else 0),
        0,
        0,
        0,
        0,
        0,
        0,
    )
    master.mav.command_long_send(*args)
    return args


def decode_set_position_target_args(args: tuple[Any, ...]) -> dict[str, Any]:
    """Test yardımcısı: set_position_target_global_int_send arg demetini alanlara ayırır."""
    m = mavutil.mavlink
    if len(args) < 15:
        return {}
    return {
        "time_boot_ms": int(args[0]),
        "target_system": int(args[1]),
        "target_component": int(args[2]),
        "coordinate_frame": int(args[3]),
        "type_mask": int(args[4]),
        "lat_int": int(args[5]),
        "lon_int": int(args[6]),
        "alt": float(args[7]),
        "frame_is_global_relative_alt_int": int(args[3]) == m.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
    }
