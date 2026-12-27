"""
Sim — the live Core-10 chemistry simulation.

Owns ChemicalState, a threading.Lock, and a background thread that runs tick()
every 10 seconds. Supports clean dependency injection (big5, state_file) for
deterministic tests, honest virtual-clock fast-forwarding in advance(), and
side-effect-free snapshots.
"""
from __future__ import annotations

import threading
import time

from src.application.infra.log import log
from src.config.config import SIM_STATE_FILE, load_big5
from .state import ChemicalState
from .tick import tick, build_initial_state, chemical_norm, biased_natural_setpoint
from .decoder import decode
from .observer import Observer
from .params import (
    CHEMICAL_PARAMS,
    DRIVE_PARAMS,
    CIRCADIAN,
    SLEEP_ENTER_ADENOSINE,
    SLEEP_WAKE_ADENOSINE,
    SLEEP_MIN_DURATION_S,
    SETPOINT_FLOOR_FRAC,
    OPPONENT_TONIC_FLOOR_FRAC,
    CHEMICAL_TOTAL_CAP_MULT,
)

_TICK_INTERVAL_S = 10.0
_CIRCADIAN_SETPOINT_SCAR_FRAC = 0.25


class Sim:
    def __init__(
        self,
        *,
        big5: dict[str, float] | None = None,
        state_file: str | None = None,
    ) -> None:
        self._state_file = state_file if state_file is not None else SIM_STATE_FILE
        self._big5: dict[str, float] = dict(big5) if big5 is not None else load_big5()
        try:
            self._state = ChemicalState.load(self._state_file)
            log("SIM", "Loaded persisted state.")
        except (FileNotFoundError, Exception):
            self._state = build_initial_state(self._big5)
            log("SIM", "Initialized fresh state from Core 10 params + Big 5.")

        self._repair_collapsed_setpoints()
        self._repair_circadian_setpoint_scars()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sleeping = bool(self._state.sleeping)
        self._sleep_elapsed_s = float(self._state.sleep_elapsed_s)
        self._observer = Observer()
        if self._sleeping and self._state.sleep_started_at is None:
            now = time.time()
            if self._sleep_elapsed_s > 0:
                self._state.sleep_started_at = now - self._sleep_elapsed_s
            else:
                self._state.sleep_started_at = now
            if self._state.last_sleep_started_at is None:
                self._state.last_sleep_started_at = self._state.sleep_started_at

    # ── Public API ─────────────────────────────────────────────────────────

    def apply_delta(self, chemical: str, magnitude: float, source: str = "") -> None:
        """
        Apply an external phasic delta (0–10 scale) to a chemical.
        Supports positive spikes and negative relief/calming deltas; total
        (tonic + phasic) is clamped within [0, normalization_max].
        """
        with self._lock:
            lvl = self._state.levels.get(chemical)
            p = CHEMICAL_PARAMS.get(chemical)
            if lvl is None or p is None:
                return
            max_total = float(p["normalization_max"]) * CHEMICAL_TOTAL_CAP_MULT
            new_phasic = lvl.phasic + float(magnitude)
            min_phasic = -lvl.tonic
            max_phasic = max(0.0, max_total - lvl.tonic)
            lvl.phasic = max(min_phasic, min(max_phasic, new_phasic))

    def apply_drive(self, drive: str, magnitude: float, source: str = "") -> None:
        """Excite or relieve an upstream neural drive (0–10 scale)."""
        if drive not in DRIVE_PARAMS:
            return
        with self._lock:
            cur = float(self._state.drives.get(drive, 0.0))
            self._state.drives[drive] = max(0.0, min(10.0, cur + float(magnitude)))

    def apply_chemistry_from_encoder(
        self,
        encoder_output: dict,
        relationship_modifier: float = 1.0,
        turn_depth: int = 0,
    ) -> dict[str, float]:
        """Run the chemistry function against encoder output."""
        from .chemistry import apply_chemistry
        with self._lock:
            return apply_chemistry(
                encoder_output,
                self._state,
                self._big5,
                relationship_modifier,
                turn_depth,
            )

    def snapshot(self) -> dict[str, dict[str, int]]:
        """Return the current decoder output (pure, thread-safe snapshot)."""
        with self._lock:
            return decode(self._state)

    def body_state(self) -> dict:
        """Compile deterministic interoceptive body-state summary for pillars."""
        from .interoception import compile_body_state
        with self._lock:
            return compile_body_state(self._state, self._big5)

    def current_time(self) -> float:
        with self._lock:
            return self._state.current_time()

    def get_big5(self) -> dict[str, float]:
        return dict(self._big5)

    def is_sleeping(self) -> bool:
        with self._lock:
            return self._sleeping

    def set_sleeping(self, sleeping: bool) -> None:
        with self._lock:
            if sleeping and not self._sleeping:
                self._enter_sleep_locked(source="external")
            elif not sleeping and self._sleeping:
                self._exit_sleep_locked(source="external")

    def _enter_sleep_locked(self, source: str = "auto") -> None:
        now = time.time()
        self._sleeping = True
        self._sleep_elapsed_s = 0.0
        self._state.sleep_started_at = now
        self._state.last_sleep_started_at = now
        self._sync_sleep_to_state()
        log("SIM", f"Sleep ON ({source}).")
        try:
            from src.application.infra.events import emit as emit_event
            emit_event(
                "activity",
                f"Went to sleep ({source})",
                {"source": "sleep", "sleeping": True, "sleep_started_at": now},
            )
        except Exception:
            pass

    def _exit_sleep_locked(self, source: str = "auto") -> None:
        now = time.time()
        started = self._state.sleep_started_at or self._state.last_sleep_started_at
        self._sleeping = False
        self._sleep_elapsed_s = 0.0
        self._state.sleep_started_at = None
        self._state.last_woke_at = now
        self._sync_sleep_to_state()
        log("SIM", f"Sleep OFF ({source}).")
        try:
            from src.application.infra.events import emit as emit_event
            duration = (now - started) if started else None
            if duration and duration > 0:
                label = f"Woke up after {duration / 3600.0:.1f}h ({source})"
            else:
                label = f"Woke up ({source})"
            emit_event(
                "activity",
                label,
                {
                    "source": "sleep",
                    "sleeping": False,
                    "last_sleep_started_at": started,
                    "last_woke_at": now,
                    "duration_s": duration,
                },
            )
        except Exception:
            pass

    def _sync_sleep_to_state(self) -> None:
        self._state.sleeping = self._sleeping
        self._state.sleep_elapsed_s = self._sleep_elapsed_s

    def _repair_collapsed_setpoints(self) -> None:
        repaired = []
        for name, lvl in self._state.levels.items():
            p = CHEMICAL_PARAMS.get(name)
            if not p:
                continue
            natural = float(p["tonic_setpoint"])
            min_sp = natural * SETPOINT_FLOOR_FRAC
            if lvl.setpoint < min_sp - 1e-12:
                lvl.setpoint = natural
                repaired.append(name)
            floor = natural * OPPONENT_TONIC_FLOOR_FRAC
            if lvl.tonic < floor:
                lvl.tonic = floor
                if name not in repaired:
                    repaired.append(name)
            max_total = float(p["normalization_max"]) * CHEMICAL_TOTAL_CAP_MULT
            if lvl.tonic > max_total:
                lvl.tonic = max_total
                lvl.phasic = min(0.0, lvl.phasic)
                if name not in repaired:
                    repaired.append(name)
            excess = (lvl.tonic + lvl.phasic) - max_total
            if excess > 0:
                lvl.phasic = max(0.0, lvl.phasic - excess)
                if name not in repaired:
                    repaired.append(name)
        if repaired:
            log("SIM", f"Repaired collapsed / overshoot state: {', '.join(repaired)}")

    def _repair_circadian_setpoint_scars(self) -> None:
        repaired = []
        for name in CIRCADIAN:
            lvl = self._state.levels.get(name)
            p = CHEMICAL_PARAMS.get(name)
            if not lvl or not p:
                continue
            natural = biased_natural_setpoint(name, self._big5)
            if natural <= 0:
                continue
            rel = abs(lvl.setpoint - natural) / natural
            if rel <= _CIRCADIAN_SETPOINT_SCAR_FRAC:
                continue
            lvl.setpoint = natural
            repaired.append(f"{name}→{natural:.2f}")
        if repaired:
            log("SIM", f"Repaired circadian setpoint scars: {', '.join(repaired)}")

    def set_chemical(self, chemical: str, tonic_value: float) -> bool:
        """Set a chemical's tonic level directly on the 0–10 scale (admin override)."""
        with self._lock:
            lvl = self._state.levels.get(chemical)
            p = CHEMICAL_PARAMS.get(chemical)
            if lvl is None or p is None:
                return False
            max_val = float(p["normalization_max"])
            lvl.tonic = max(0.0, min(max_val, float(tonic_value)))
            lvl.phasic = 0.0
            return True

    def reset_to_baseline(self) -> dict[str, float]:
        """Full chemistry reset to natural Big-5-biased baselines (awake, zero clock offset)."""
        with self._lock:
            self._state = build_initial_state(self._big5)
            self._sleeping = False
            self._sleep_elapsed_s = 0.0
            self._state.sleep_started_at = None
            self._state.last_sleep_started_at = None
            self._state.last_woke_at = None
            self._sync_sleep_to_state()
            self._observer = Observer()
            self._state.save(self._state_file)
            norms = {
                name: round(chemical_norm(self._state, name), 2)
                for name in CHEMICAL_PARAMS
            }
        log("SIM", "Reset to baseline (awake).")
        return norms

    def advance(self, hours: float) -> None:
        """
        Fast-forward simulation time by `hours` in 10s steps, advancing the
        virtual circadian clock offset honestly on every step.
        """
        steps = max(1, int(round(hours * 3600.0 / _TICK_INTERVAL_S)))
        base_now = time.time()
        with self._lock:
            for _ in range(steps):
                self._state.clock_offset_s += _TICK_INTERVAL_S
                self._maybe_toggle_sleep_locked(_TICK_INTERVAL_S)
                tick(self._state, _TICK_INTERVAL_S, sleeping=self._sleeping, now=base_now)

    def raw_snapshot(self) -> tuple[dict, bool]:
        """Return (levels_dict, sleeping) without side effects."""
        with self._lock:
            levels = {
                name: {
                    "tonic":       lvl.tonic,
                    "phasic":      lvl.phasic,
                    "setpoint":    lvl.setpoint,
                    "sensitivity": lvl.sensitivity,
                }
                for name, lvl in self._state.levels.items()
            }
            return levels, self._sleeping

    def drives_snapshot(self) -> dict[str, float]:
        """Return active upstream neural drives (for secretion queue / UI)."""
        with self._lock:
            return {k: round(float(v), 3) for k, v in self._state.drives.items()}

    def sleep_info(self) -> dict:
        with self._lock:
            return {
                "sleeping": self._sleeping,
                "sleep_elapsed_s": self._sleep_elapsed_s,
                "sleep_started_at": self._state.sleep_started_at,
                "last_sleep_started_at": self._state.last_sleep_started_at,
                "last_woke_at": self._state.last_woke_at,
            }

    def save(self) -> None:
        with self._lock:
            self._state.save(self._state_file)

    # ── Auto-sleep ─────────────────────────────────────────────────────────

    def _maybe_toggle_sleep_locked(self, dt: float) -> None:
        ade = chemical_norm(self._state, "adenosine")
        if not self._sleeping and ade >= SLEEP_ENTER_ADENOSINE:
            self._enter_sleep_locked(source=f"auto adenosine={ade:.1f}")
        elif self._sleeping:
            self._sleep_elapsed_s += dt
            if (
                self._sleep_elapsed_s >= SLEEP_MIN_DURATION_S
                and ade <= SLEEP_WAKE_ADENOSINE
            ):
                self._exit_sleep_locked(source=f"auto adenosine={ade:.1f}")
            else:
                self._sync_sleep_to_state()

    # ── Background tick thread ─────────────────────────────────────────────

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._tick_loop, daemon=True, name="sim-tick")
        self._thread.start()
        log("SIM", f"Tick thread started (interval={_TICK_INTERVAL_S}s).")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=15)
        self.save()
        log("SIM", "Tick thread stopped; state saved.")

    def _tick_loop(self) -> None:
        last_tick = time.time()
        save_counter = 0
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=_TICK_INTERVAL_S)
            now = time.time()
            dt = min(now - last_tick, 60.0)
            last_tick = now

            with self._lock:
                self._maybe_toggle_sleep_locked(dt)
                tick(self._state, dt, sleeping=self._sleeping)
                self._observer.observe(self._state, dt, self._sleeping)

            save_counter += 1
            if save_counter >= 18:
                self.save()
                save_counter = 0
