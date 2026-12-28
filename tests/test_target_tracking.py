"""Ortak hedef tespiti / kilitlenme / actuator katmanı testleri (YOLO ve Qt gerekmez)."""

from __future__ import annotations

import logging
import socket
from types import SimpleNamespace

import numpy as np

from actuator_interface import ActuatorInterface, ControlCommand
from main_logic import LockFsmConfig, LockState
from target_tracking import Detection, TargetTracker, detect_best_target


class _T:
    """torch tensor benzeri: ``.item()`` ve ``.tolist()``."""

    def __init__(self, v):
        self._v = v

    def item(self):
        return self._v

    def tolist(self):
        return list(self._v)


class _Boxes:
    def __init__(self, rows):
        # rows: (cls, conf, (x1, y1, x2, y2))
        self.cls = [_T(r[0]) for r in rows]
        self.conf = [_T(r[1]) for r in rows]
        self.xyxy = [_T(r[2]) for r in rows]

    def __len__(self):
        return len(self.conf)


def _model(rows, names=None):
    result = SimpleNamespace(boxes=_Boxes(rows), names=names or {0: "person", 4: "airplane"})
    return lambda frame, **_kw: [result]


FRAME = np.zeros((480, 640, 3), dtype=np.uint8)


def _detect(rows, class_id: int | None = 4, class_label: str | None = "airplane"):
    return detect_best_target(
        _model(rows), FRAME, class_id=class_id, class_label=class_label, min_conf=0.5
    )


def test_detect_picks_highest_conf_target_class():
    d = _detect(
        [
            (0, 0.99, (0, 0, 50, 50)),  # person: filtrelenir
            (4, 0.60, (10, 10, 60, 60)),
            (4, 0.90, (100, 100, 200, 180)),
        ]
    )
    assert d == Detection(100, 100, 200, 180, 0.90)


def test_detect_respects_min_conf_and_returns_none():
    assert _detect([(4, 0.3, (10, 10, 60, 60))]) is None


def test_detect_clamps_box_and_drops_degenerate():
    d = _detect([(4, 0.8, (-20, -5, 9999, 470)), (4, 0.95, (30, 30, 30, 80))])
    assert d == Detection(0, 0, 639, 470, 0.8)


def test_detect_without_class_filter_accepts_any_class():
    d = _detect([(0, 0.7, (10, 10, 60, 60))], class_id=None, class_label=None)
    assert d is not None and d.conf == 0.7


def _centered(size=200):
    half = size // 2
    return Detection(320 - half, 240 - half, 320 + half, 240 + half, 0.9)


def test_tracker_locks_after_required_time_and_reports_on_loss():
    lost = []
    tracker = TargetTracker(
        LockFsmConfig(lock_required_sec=1.0, lost_grace_sec=0.2),
        on_lock_lost=lambda s, e: lost.append((s, e)),
        logger=logging.getLogger("test"),
    )
    r = tracker.step(0.0, _centered(), 640, 480)
    assert r.fsm_state == LockState.LOCKING and r.locking
    r = tracker.step(1.1, _centered(), 640, 480)
    assert r.fsm_state == LockState.LOCKED
    cx, cy, w, h = r.competition_box()
    assert (cx, cy, w, h) == (320, 240, 200, 200)

    tracker.step(1.2, None, 640, 480)
    r = tracker.step(1.5, None, 640, 480)
    assert r.display_state == LockState.LOST
    assert lost == [(1.1, 1.5)]
    assert r.competition_box() == (0, 0, 0, 0)


def test_tracker_steers_toward_off_center_target_even_in_search():
    tracker = TargetTracker(logger=logging.getLogger("test"))
    right_low = Detection(560, 380, 640, 460, 0.9)
    r = tracker.step(0.0, right_low, 640, 480)
    assert r.fsm_state == LockState.SEARCH
    assert r.yaw_cmd > 0  # hedef sağda → sağa dön
    assert r.pitch_cmd < 0  # hedef aşağıda → aşağı
    assert not r.locking


def test_tracker_zero_command_without_detection():
    r = TargetTracker(logger=logging.getLogger("test")).step(0.0, None, 640, 480)
    assert (r.yaw_cmd, r.pitch_cmd) == (0, 0)


def _udp_receiver():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(0.3)
    return sock


def test_actuator_dry_run_sends_nothing():
    rx = _udp_receiver()
    try:
        act = ActuatorInterface(logging.getLogger("test"), dry_run=True, addr=rx.getsockname())
        assert act.send(ControlCommand(10, -10)) is False
        try:
            rx.recvfrom(1024)
            raise AssertionError("dry_run iken paket gönderildi")
        except TimeoutError:
            pass
        act.close()
    finally:
        rx.close()


def test_actuator_sends_clamped_and_skips_duplicates():
    rx = _udp_receiver()
    try:
        act = ActuatorInterface(
            logging.getLogger("test"), dry_run=False, addr=rx.getsockname(), max_cmd=50
        )
        assert act.send(ControlCommand(500, -7)) is True
        data, _ = rx.recvfrom(1024)
        assert data == b'{"yaw": 50, "pitch": -7}'
        assert act.send(ControlCommand(500, -7)) is False  # aynı komut tekrar gitmez
        act.close()
    finally:
        rx.close()
