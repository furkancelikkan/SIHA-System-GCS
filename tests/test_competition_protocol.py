"""competition_protocol: doküman 2026 paket formatları (ağ yok)."""

from datetime import UTC, datetime

import pytest

from competition_protocol import (
    TelemetryInput,
    build_kamikaze_packet,
    build_lock_packet,
    build_telemetry_packet,
    ms_from_time_obj,
    parse_login_team_number,
    parse_qr_coordinate,
    parse_telemetry_response,
    time_obj_from_ms,
    wrap_0_360,
    wrap_pm180,
)


def _ms(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0, sec: int = 0, us: int = 0
) -> int:
    return int(datetime(year, month, day, hour, minute, sec, us, tzinfo=UTC).timestamp() * 1000)


def _inp(**kw) -> TelemetryInput:
    base = dict(enlem=41.5, boylam=36.1, irtifa=50.0, batarya=80.0)
    base.update(kw)
    return TelemetryInput(**base)  # type: ignore[arg-type]


# --- saat -------------------------------------------------------------------


def test_time_obj_roundtrip_same_day() -> None:
    t = _ms(2026, 7, 14, 11, 29, 4, 653000)
    obj = time_obj_from_ms(t)
    assert obj == {"gun": 14, "saat": 11, "dakika": 29, "saniye": 4, "milisaniye": 653}
    assert ms_from_time_obj(obj, reference_ms=t + 5_000) == t


def test_time_obj_without_day_crosses_midnight() -> None:
    server = _ms(2026, 7, 15, 0, 0, 1)  # sunucu gece yarısını geçti
    local_ref = _ms(2026, 7, 14, 23, 59, 59)  # yerel saat henüz geçmedi
    obj = time_obj_from_ms(server, include_day=False)
    assert "gun" not in obj
    assert ms_from_time_obj(obj, reference_ms=local_ref) == server


def test_time_obj_with_day_crosses_month() -> None:
    server = _ms(2026, 8, 1, 0, 0, 0, 500000)
    local_ref = _ms(2026, 7, 31, 23, 59, 58)
    assert ms_from_time_obj(time_obj_from_ms(server), reference_ms=local_ref) == server


def test_ms_from_bad_time_obj_is_none() -> None:
    assert ms_from_time_obj({"saat": "x"}, reference_ms=0) is None


# --- telemetri --------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"), [(350.0, -10.0), (10.0, 10.0), (180.0, 180.0), (-190.0, 170.0)]
)
def test_wrap_pm180(raw: float, expected: float) -> None:
    assert wrap_pm180(raw) == pytest.approx(expected)


def test_wrap_0_360() -> None:
    assert wrap_0_360(-90.0) == pytest.approx(270.0)
    assert wrap_0_360(720.0) == pytest.approx(0.0)


def test_unity_euler_angles_are_normalized_into_spec_ranges() -> None:
    """Unity eulerAngles: -5° pitch 355 olarak gelir; paket -5 göndermeli (aksi hâlde geçersiz)."""
    res = build_telemetry_packet(
        _inp(dikilme=355.0, yatis=330.0, yonelme=-30.0), takim_numarasi=1, fallback_time_ms=0
    )
    assert res.ok
    p = res.payload
    assert p is not None
    assert p["iha_dikilme"] == pytest.approx(-5.0)
    assert p["iha_yatis"] == pytest.approx(-30.0)
    assert p["iha_yonelme"] == pytest.approx(330.0)


def test_roll_beyond_90_is_clamped_with_warning() -> None:
    res = build_telemetry_packet(_inp(yatis=120.0), takim_numarasi=1, fallback_time_ms=0)
    assert res.ok and res.payload is not None
    assert res.payload["iha_yatis"] == 90.0
    assert any("iha_yatis" in w for w in res.warnings)


def test_missing_position_or_team_blocks_packet() -> None:
    assert not build_telemetry_packet(_inp(enlem=None), 1, 0).ok
    assert not build_telemetry_packet(_inp(), None, 0).ok
    assert not build_telemetry_packet(_inp(boylam=float("nan")), 1, 0).ok


def test_lock_flag_requires_nonzero_target_box() -> None:
    res = build_telemetry_packet(_inp(kilitlenme=1), 1, 0)
    assert res.payload is not None and res.payload["iha_kilitlenme"] == 0

    res = build_telemetry_packet(
        _inp(
            kilitlenme=1,
            hedef_merkez_x=300,
            hedef_merkez_y=230,
            hedef_genislik=30,
            hedef_yukseklik=43,
        ),
        1,
        0,
    )
    p = res.payload
    assert p is not None
    assert (p["iha_kilitlenme"], p["hedef_merkez_X"], p["hedef_genislik"]) == (1, 300, 30)


def test_target_fields_zeroed_when_not_locking() -> None:
    res = build_telemetry_packet(_inp(kilitlenme=0, hedef_merkez_x=50, hedef_genislik=9), 1, 0)
    p = res.payload
    assert p is not None
    assert p["hedef_merkez_X"] == 0 and p["hedef_genislik"] == 0


def test_gps_time_prefers_vehicle_clock() -> None:
    gps = {"saat": 11, "dakika": 38, "saniye": 37, "milisaniye": 654}
    res = build_telemetry_packet(_inp(gps_saati=gps), 1, fallback_time_ms=0)
    assert res.payload is not None and res.payload["gps_saati"] == gps
    assert not any("gps_saati" in w for w in res.warnings)


def test_packet_has_exactly_spec_fields() -> None:
    res = build_telemetry_packet(_inp(), 1, 0)
    assert res.payload is not None
    assert set(res.payload) == {
        "takim_numarasi",
        "iha_enlem",
        "iha_boylam",
        "iha_irtifa",
        "iha_dikilme",
        "iha_yonelme",
        "iha_yatis",
        "iha_hiz",
        "iha_batarya",
        "iha_otonom",
        "iha_kilitlenme",
        "hedef_merkez_X",
        "hedef_merkez_Y",
        "hedef_genislik",
        "hedef_yukseklik",
        "gps_saati",
    }


# --- cevaplar ---------------------------------------------------------------

SPEC_TELEMETRY_RESPONSE = {
    "sunucusaati": {"gun": 13, "saat": 11, "dakika": 38, "saniye": 38, "milisaniye": 739},
    "konumBilgileri": [
        {
            "takim_numarasi": 1,
            "iha_enlem": 41.5118256,
            "iha_boylam": 36.11993,
            "iha_irtifa": 36.0,
            "iha_dikilme": -8.0,
            "iha_yonelme": 127,
            "iha_yatis": 19.0,
            "iha_hizi": 41.0,
            "zaman_farki": 467,
        },
        {"takim_numarasi": 2, "iha_enlem": "bozuk"},
    ],
}


def test_parse_spec_telemetry_response() -> None:
    st, rivals = parse_telemetry_response(SPEC_TELEMETRY_RESPONSE)
    assert st is not None and st["saat"] == 11
    assert len(rivals) == 1  # bozuk satır atlanır
    r = rivals[0]
    assert (r.takim_numarasi, r.hiz, r.zaman_farki_ms) == (1, 41.0, 467)
    assert r.enlem == pytest.approx(41.5118256)


@pytest.mark.parametrize(
    ("body", "team"), [(7, 7), ("7", 7), ({"takim_numarasi": 3}, 3), ("x", None), (True, None)]
)
def test_parse_login_team_number(body: object, team: int | None) -> None:
    assert parse_login_team_number(body) == team


def test_lock_and_kamikaze_packets_use_spec_keys() -> None:
    t = _ms(2026, 7, 14, 11, 41, 3, 141000)
    lock = build_lock_packet(t)
    assert lock == {
        "kilitlenmeBitisZamani": {"saat": 11, "dakika": 41, "saniye": 3, "milisaniye": 141},
        "otonom_kilitlenme": 1,
    }
    kam = build_kamikaze_packet(t - 14_000, t, "teknofest2026")
    assert set(kam) == {"kamikazeBaslangicZamani", "kamikazeBitisZamani", "qrMetni"}
    assert kam["kamikazeBaslangicZamani"]["saniye"] == 49


def test_parse_qr_coordinate() -> None:
    assert parse_qr_coordinate({"qrEnlem": 41.5, "qrBoylam": 36.1}) == (41.5, 36.1)
    assert parse_qr_coordinate({}) is None
