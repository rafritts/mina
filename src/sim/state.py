"""
ChemicalState — the sim's internal representation of neurochemical state.

All chemical levels live on a unified 0–10 physiological working scale:
  tonic       — slow background level (0–10)
  setpoint    — adapted personal baseline (0–10)
  phasic      — transient event spike OR dip (signed; tonic + phasic >= 0)
  sensitivity — receptor gain multiplier (Class 4 habituation / sensitization)

Additionally tracks:
  drives      — decaying upstream neural drive traces (0–10) that feed slow
                Class 2 peptides and the Class 3 HPA cascade over minutes
  sim_time_s  — optional virtual clock offset used by admin advance() so
                fast-forwarding walks the circadian clock honestly
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field

from .params import CHEMICAL_PARAMS, DRIVE_PARAMS, LEGACY_NORM_MAX

SCHEMA_VERSION = 2


@dataclass
class ChemicalLevel:
    tonic: float              # 0–10 slow background level
    setpoint: float           # 0–10 adapted baseline
    phasic: float = 0.0       # signed transient spike or dip
    sensitivity: float = 1.0  # receptor gain multiplier (Class 4 dynamics)


@dataclass
class ChemicalState:
    levels: dict[str, ChemicalLevel] = field(default_factory=dict)
    drives: dict[str, float] = field(default_factory=dict)
    last_updated: float = field(default_factory=time.time)
    # Virtual clock offset (seconds) added to wall clock when sim.advance() runs.
    clock_offset_s: float = 0.0
    # Previous tick's normalized values — updated by tick(), NEVER by read-only decode().
    prev_normalized: dict[str, float] = field(default_factory=dict)
    # Sleep / consciousness persistence.
    sleeping: bool = False
    sleep_elapsed_s: float = 0.0
    sleep_started_at: float | None = None
    last_sleep_started_at: float | None = None
    last_woke_at: float | None = None

    def current_time(self, now: float | None = None) -> float:
        """Effective simulation clock timestamp (wall clock + advance offset)."""
        base = time.time() if now is None else now
        return base + self.clock_offset_s

    # ── Serialization ──────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "levels": {
                name: {
                    "tonic":       lvl.tonic,
                    "setpoint":    lvl.setpoint,
                    "phasic":      lvl.phasic,
                    "sensitivity": lvl.sensitivity,
                }
                for name, lvl in self.levels.items()
            },
            "drives": {k: round(float(v), 4) for k, v in self.drives.items()},
            "last_updated": self.last_updated,
            "clock_offset_s": self.clock_offset_s,
            "prev_normalized": self.prev_normalized,
            "sleeping": self.sleeping,
            "sleep_elapsed_s": self.sleep_elapsed_s,
            "sleep_started_at": self.sleep_started_at,
            "last_sleep_started_at": self.last_sleep_started_at,
            "last_woke_at": self.last_woke_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> ChemicalState:
        version = int(d.get("schema_version") or 1)
        raw_levels = d.get("levels") or {}
        levels: dict[str, ChemicalLevel] = {}

        for name, p in CHEMICAL_PARAMS.items():
            v = raw_levels.get(name)
            if isinstance(v, dict):
                tonic = float(v.get("tonic", p["tonic_setpoint"]))
                setpoint = float(v.get("setpoint", p["tonic_setpoint"]))
                phasic = float(v.get("phasic", 0.0))
                sensitivity = float(v.get("sensitivity", 1.0))

                # Auto-migrate legacy v1 mixed-unit files (nM/pg/mL) → 0–10 scale.
                if version < 2:
                    old_max = LEGACY_NORM_MAX.get(name, 10.0)
                    scale = 10.0 / old_max if old_max > 0 else 1.0
                    tonic *= scale
                    setpoint *= scale
                    phasic *= scale

                levels[name] = ChemicalLevel(
                    tonic=max(0.0, tonic),
                    setpoint=max(0.0, setpoint),
                    phasic=phasic,
                    sensitivity=max(0.3, min(1.5, sensitivity)),
                )
            else:
                base = float(p["tonic_setpoint"])
                levels[name] = ChemicalLevel(
                    tonic=base,
                    setpoint=base,
                    phasic=0.0,
                    sensitivity=1.0,
                )

        raw_drives = d.get("drives") or {}
        drives = {
            name: max(0.0, min(10.0, float(raw_drives.get(name, 0.0) or 0.0)))
            for name in DRIVE_PARAMS
        }

        def _opt_float(key: str) -> float | None:
            v = d.get(key)
            if v is None or v == "":
                return None
            try:
                return float(v)
            except (TypeError, ValueError):
                return None

        sleeping = bool(d.get("sleeping", False))
        sleep_started = _opt_float("sleep_started_at")
        if sleeping and sleep_started is None:
            elapsed = float(d.get("sleep_elapsed_s", 0.0) or 0.0)
            if elapsed > 0:
                sleep_started = time.time() - elapsed

        prev_norm = {
            k: float(v)
            for k, v in (d.get("prev_normalized") or {}).items()
            if k in CHEMICAL_PARAMS
        }

        return cls(
            levels=levels,
            drives=drives,
            last_updated=float(d.get("last_updated", time.time())),
            clock_offset_s=float(d.get("clock_offset_s", 0.0) or 0.0),
            prev_normalized=prev_norm,
            sleeping=sleeping,
            sleep_elapsed_s=float(d.get("sleep_elapsed_s", 0.0)),
            sleep_started_at=sleep_started,
            last_sleep_started_at=_opt_float("last_sleep_started_at") or sleep_started,
            last_woke_at=_opt_float("last_woke_at"),
        )

    def save(self, path: str) -> None:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{time.time_ns()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)
            f.write("\n")
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str) -> ChemicalState:
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
