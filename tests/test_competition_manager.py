"""CompetitionManager ↔ sahte yarışma sunucusu (tools/mock_competition_server.py) uçtan uca."""

import time

import pytest

from CompetitionManager import CompetitionManager
from tools.mock_competition_server import start_server


@pytest.fixture
def server():
    srv, state = start_server(
        port=0,
        team=7,
        hss=[{"id": 0, "hssEnlem": 41.0, "hssBoylam": 29.0, "hssYaricap": 50}],
    )
    yield f"http://127.0.0.1:{srv.server_address[1]}", state
    srv.shutdown()


def _cm(url: str, logs: list[str]) -> CompetitionManager:
    return CompetitionManager(base_url=url, log=logs.append, timeout_sec=2.0)


def _vehicle(cm: CompetitionManager, **kw) -> None:
    base = dict(
        enlem=41.0, boylam=29.0, irtifa=80.0, dikilme=355.0, yonelme=90.0, yatis=10.0, hiz=22.0
    )
    base.update(kw)
    cm.update_telemetry_snapshot(batarya=70.0, **base)  # type: ignore[arg-type]


def test_login_uses_kadi_and_reads_team_number(server) -> None:
    url, _ = server
    logs: list[str] = []
    cm = _cm(url, logs)
    assert cm.login("aquila", "aquila")
    assert cm.takim_numarasi == 7
    assert not _cm(url, logs).login("aquila", "yanlis")


def test_server_time_object_sets_offset(server) -> None:
    url, _ = server
    cm = _cm(url, [])
    assert cm.login("aquila", "aquila")
    server_ms = cm.get_server_time()
    assert server_ms is not None
    assert cm.server_offset_ms is not None
    assert abs(cm.server_offset_ms) < 2_000  # aynı makine: fark küçük olmalı
    assert abs(server_ms - time.time() * 1000) < 2_000


def test_telemetry_is_accepted_and_rivals_parsed(server) -> None:
    url, state = server
    got: list = []
    cm = _cm(url, [])
    cm.on_rivals = got.append
    assert cm.login("aquila", "aquila")
    _vehicle(cm)
    cm._post_telemetry_once()

    assert len(state.telemetry) == 1, "sunucu paketi kabul etmeli (aralıklar doğru)"
    sent = state.telemetry[0]
    assert sent["iha_dikilme"] == pytest.approx(-5.0)
    assert sent["takim_numarasi"] == 7

    rivals, rx = cm.rivals()
    assert rx is not None
    assert {r.takim_numarasi for r in rivals} == {8, 9}, "kendi takımımız listeden çıkarılmalı"
    assert got and len(got[0]) == 2


def test_invalid_state_is_not_sent(server) -> None:
    url, state = server
    logs: list[str] = []
    cm = _cm(url, logs)
    assert cm.login("aquila", "aquila")
    _vehicle(cm, enlem=None)
    cm._post_telemetry_once()
    assert state.telemetry == []
    assert any("iha_enlem" in m for m in logs)


def test_unauthenticated_telemetry_triggers_relogin(server) -> None:
    url, state = server
    cm = _cm(url, [])
    assert cm.login("aquila", "aquila")
    state.sessions.clear()  # sunucu oturumu düşürdü
    _vehicle(cm)
    cm._post_telemetry_once()  # 401 → yeniden giriş
    time.sleep(0.6)  # 2 Hz sınırı
    cm._post_telemetry_once()
    assert len(state.telemetry) == 1


def test_lock_packet_sent_once_per_lock(server) -> None:
    url, state = server
    cm = _cm(url, [])
    assert cm.login("aquila", "aquila")
    end_ms = time.time() * 1000
    r = cm.send_kilitlenme_bilgisi(end_ms)
    assert r is not None and r.status_code == 200
    assert cm.send_kilitlenme_bilgisi(end_ms) is None
    assert len(state.locks) == 1
    assert state.locks[0]["otonom_kilitlenme"] == 1
    assert set(state.locks[0]["kilitlenmeBitisZamani"]) == {
        "saat",
        "dakika",
        "saniye",
        "milisaniye",
    }


def test_kamikaze_qr_and_hss_endpoints(server) -> None:
    url, state = server
    cm = _cm(url, [])
    assert cm.login("aquila", "aquila")
    now = time.time() * 1000
    r = cm.send_kamikaze_bilgisi(now - 10_000, now, "teknofest2026")
    assert r is not None and r.status_code == 200
    assert state.kamikaze[0]["qrMetni"] == "teknofest2026"
    assert cm.get_qr_koordinati() == pytest.approx((41.51238882, 36.11935778))
    zones = cm.get_hss_koordinatlari()
    assert zones and zones[0]["hssYaricap"] == 50.0
