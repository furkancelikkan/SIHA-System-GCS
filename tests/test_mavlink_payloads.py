"""MAVLink komut yükleri: gerçek bağlantı olmadan type_mask ve argümanlar."""

from pymavlink import mavutil

from mavlink_payloads import (
    command_long_arm_disarm_send,
    decode_set_position_target_args,
    position_target_type_mask_lat_lon_alt_only,
    set_position_target_global_int_send,
)


class _MockMav:
    def __init__(self) -> None:
        self.set_position_calls: list[tuple] = []
        self.command_long_calls: list[tuple] = []

    def set_position_target_global_int_send(self, *args: object) -> None:
        self.set_position_calls.append(args)

    def command_long_send(self, *args: object) -> None:
        self.command_long_calls.append(args)


class MockMavlinkMaster:
    """pymavlink master yerine kayıt tutan sınıf (UI açmadan test)."""

    target_system = 1
    target_component = 1

    def __init__(self) -> None:
        self.mav = _MockMav()


def test_set_position_target_type_mask_matches_expected_bits() -> None:
    m = mavutil.mavlink
    mask = position_target_type_mask_lat_lon_alt_only()
    assert mask & m.POSITION_TARGET_TYPEMASK_VX_IGNORE
    assert mask & m.POSITION_TARGET_TYPEMASK_YAW_IGNORE
    assert mask & m.POSITION_TARGET_TYPEMASK_FORCE_SET


def test_set_position_target_send_records_lat_lon_ints() -> None:
    master = MockMavlinkMaster()
    set_position_target_global_int_send(master, 41.0123456, 29.0654321, 100.5, time_boot_ms=12345)
    assert len(master.mav.set_position_calls) == 1
    args = master.mav.set_position_calls[0]
    decoded = decode_set_position_target_args(tuple(args))
    assert decoded["time_boot_ms"] == 12345
    assert decoded["target_system"] == 1
    assert decoded["target_component"] == 1
    assert decoded["frame_is_global_relative_alt_int"] is True
    assert decoded["type_mask"] == position_target_type_mask_lat_lon_alt_only()
    assert decoded["lat_int"] == int(round(41.0123456 * 1.0e7))
    assert decoded["lon_int"] == int(round(29.0654321 * 1.0e7))
    assert decoded["alt"] == 100.5


def test_command_long_arm_disarm_send() -> None:
    master = MockMavlinkMaster()
    command_long_arm_disarm_send(master, True)
    assert len(master.mav.command_long_calls) == 1
    a = master.mav.command_long_calls[0]
    m = mavutil.mavlink
    assert a[0] == 1 and a[1] == 1
    assert a[2] == m.MAV_CMD_COMPONENT_ARM_DISARM
    assert a[4] == 1
