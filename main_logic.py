"""
Kilitlenme Sonlu Durum Makinesi (FSM) — arama, kilitlenme süresi, kilit aktif, kayıp.

Durumlar
--------
SEARCH   : YOLO ile tarama; hedef yok veya merkezde değil.
LOCKING  : Hedef vizör merkez toleransında; 4 sn boyunca kalırsa LOCKED.
LOCKED   : Kilit başarılı; sunucuya başarı paketi bu geçişte tetiklenir (callback).
LOST     : Kısa süreli gösterim — hedef 200 ms üzeri kayboldu; sonra SEARCH (+ bitiş callback'i).

``main.py`` video döngüsü her karede ``LockOnFsm.step(...)`` çağırır.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto

from state import SharedState


class LockState(Enum):
    SEARCH = auto()
    LOCKING = auto()
    LOCKED = auto()
    LOST = auto()


OnLockAcquired = Callable[[], None]
OnLockLost = Callable[[float, float], None]


@dataclass
class LockFsmConfig:
    """FSM parametreleri (Teknofest / görüntü toleransı için ayarlanabilir)."""

    lock_required_sec: float = 4.0
    lost_grace_sec: float = 0.2
    center_tolerance: float = 0.15
    min_target_area_ratio: float = 0.05


class LockOnFsm:
    """
    Merkez toleransı: ``|ex|`` ve ``|ey|`` (normalize [-1,1]) <= ``center_tolerance``.
    """

    def __init__(
        self,
        cfg: LockFsmConfig,
        logger,
        on_lock_acquired: OnLockAcquired,
        on_lock_lost: OnLockLost,
    ) -> None:
        self.cfg = cfg
        self._log = logger
        self._on_lock_acquired = on_lock_acquired
        self._on_lock_lost = on_lock_lost

        self.state = LockState.SEARCH
        self.lock_start_time: float | None = None
        self.grace_start_time: float | None = None
        self.lock_accumulated_loss = 0.0
        self._lock_success_fired = False
        self._locked_at_wall: float | None = None

    def reset(self) -> None:
        """Acil durum / oturum sonu için."""
        self.state = LockState.SEARCH
        self.lock_start_time = None
        self.grace_start_time = None
        self.lock_accumulated_loss = 0.0
        self._lock_success_fired = False
        self._locked_at_wall = None

    @staticmethod
    def center_gate(
        ex: float,
        ey: float,
        track_ok: bool,
        target_valid: bool,
        tol: float,
    ) -> bool:
        if not (track_ok and target_valid):
            return False
        return (abs(ex) <= tol) and (abs(ey) <= tol)

    def step(
        self,
        now: float,
        *,
        track_ok: bool,
        target_ratio: float,
        ex: float,
        ey: float,
    ) -> LockState:
        """
        Tek karelik geçiş. ``LOCKED`` sonrası hedef kaybında bir kez ``LOST`` döner (HUD),
        dahili durum aynı çağrıda ``SEARCH`` olur.
        """
        tol = self.cfg.center_tolerance
        min_r = self.cfg.min_target_area_ratio
        grace = self.cfg.lost_grace_sec
        need = self.cfg.lock_required_sec

        target_valid = track_ok and (target_ratio >= min_r)
        in_center = self.center_gate(ex, ey, track_ok, target_valid, tol)

        locking_ok = in_center  # LOCKING süresi sadece merkez + geçerli hedefte akar
        locked_sees_target = track_ok and target_valid  # LOCKED iken hedef görüntüden düştü mü?

        # --- LOCKED: hedef kaybı (vizörden çıkış = tespit/alan kaybı) ---
        if self.state == LockState.LOCKED:
            if locked_sees_target:
                self.grace_start_time = None
                return LockState.LOCKED

            if self.grace_start_time is None:
                self.grace_start_time = now
            elif (now - self.grace_start_time) >= grace:
                started = self._locked_at_wall if self._locked_at_wall is not None else now
                self._on_lock_lost(started, now)
                self._log.info(
                    "FSM: LOCKED → LOST (hedef 200 ms üzeri yok) → SEARCH; kilit bitişi bildirildi."
                )
                self._reset_after_lost()
                return LockState.LOST
            return LockState.LOCKED

        # --- LOCKING ---
        if self.state == LockState.LOCKING:
            if locking_ok:
                if self.grace_start_time is not None:
                    self.lock_accumulated_loss += now - self.grace_start_time
                    self.grace_start_time = None
                if self.lock_start_time is None:
                    self.lock_start_time = now
                elapsed = (now - self.lock_start_time) - self.lock_accumulated_loss
                if elapsed >= need and not self._lock_success_fired:
                    self._locked_at_wall = now
                    self._on_lock_acquired()
                    self._lock_success_fired = True
                    self.state = LockState.LOCKED
                    self.grace_start_time = None
                    self._log.info("FSM: LOCKING → LOCKED (%.2f s kilit süresi tamam).", need)
                    return LockState.LOCKED

                return LockState.LOCKING

            # Merkezde değil veya hedef geçersiz → tolerans süresi
            if self.grace_start_time is None:
                self.grace_start_time = now
            elif (now - self.grace_start_time) >= grace:
                self._log.info(
                    "FSM: LOCKING → SEARCH (hedef merkezde değil / kayıp, 200 ms aşıldı)."
                )
                self._reset_locking()
                self.state = LockState.SEARCH
                return LockState.SEARCH
            return LockState.LOCKING

        # --- SEARCH ---
        if self.state == LockState.SEARCH:
            if locking_ok:
                self.state = LockState.LOCKING
                self.lock_start_time = now
                self.grace_start_time = None
                self.lock_accumulated_loss = 0.0
                self._lock_success_fired = False
                self._log.info("FSM: SEARCH → LOCKING (hedef merkez toleransında).")
                return LockState.LOCKING
            return LockState.SEARCH

        # LOST harici — tek karelik LOST döndürme yukarıda LOCKED dalında
        return self.state

    def _reset_locking(self) -> None:
        self.lock_start_time = None
        self.grace_start_time = None
        self.lock_accumulated_loss = 0.0
        self._lock_success_fired = False
        self._locked_at_wall = None

    def _reset_after_lost(self) -> None:
        self._reset_locking()
        self.state = LockState.SEARCH


def update_shared_lock_telemetry(shared_state: SharedState, fsm: LockOnFsm) -> None:
    """lock_status: LOCKING veya LOCKED iken True (yarışma telemetrisi için)."""
    active = fsm.state in (LockState.LOCKING, LockState.LOCKED)
    shared_state.update_telemetry(lock_status=active)


def hud_style_for_state(display: LockState) -> tuple[tuple[int, int, int], int, str]:
    """
    BGR renk, çerçeve kalınlığı, üst durum metni.
    SEARCH: yeşil; LOCKING: turuncu (merkezde tutma); LOCKED: kırmızı + LOCK ACTIVE; LOST: sarı (tek kare).
    """
    if display == LockState.SEARCH:
        return (0, 255, 0), 2, "SEARCH"
    if display == LockState.LOCKING:
        return (0, 165, 255), 3, "LOCKING"
    if display == LockState.LOCKED:
        return (0, 0, 255), 4, "LOCK ACTIVE"
    if display == LockState.LOST:
        return (0, 255, 255), 3, "LOST"
    return (200, 200, 200), 2, str(display.name)
