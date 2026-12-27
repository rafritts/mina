"""
Decoder — pure, deterministic snapshot of ChemicalState into compact integer JSON.

Side-effect-free: never mutates state.prev_normalized (tick() owns rate tracking).

Output schema per chemical (all whole numbers on the 0–10 scale):
  normalized  — current level (tonic + phasic)
  setpoint    — adapted personal baseline
  gap         — normalized minus circadian-adjusted target (noise-floored at <1.0)
  rate        — change since previous tick (noise-floored at <1.0)

Core chemicals always present: DA, 5-HT, NE, epinephrine, cortisol, oxytocin.
Remaining Core 10 chemicals shown when |gap| >= threshold.
"""
from __future__ import annotations

from .state import ChemicalState
from .params import CHEMICAL_PARAMS
from .tick import _circadian_offset, _hour_of_day

_CORE = frozenset({
    "dopamine",
    "serotonin",
    "norepinephrine",
    "epinephrine",
    "cortisol",
    "oxytocin",
})
_GAP_THRESHOLD = 2

_GAP_NOISE_FLOOR = 1.0
_RATE_NOISE_FLOOR = 1.0

# Sleep / circadian axis: only surface in compact table when hard to ignore.
_SLEEP_AXIS_GAP_THRESHOLD: dict[str, int] = {
    "melatonin": 4,
    "adenosine": 4,
}


def _gap_threshold(name: str) -> int:
    return _SLEEP_AXIS_GAP_THRESHOLD.get(name, _GAP_THRESHOLD)


def _quantize_delta(raw: float, floor: float) -> int:
    if abs(raw) < floor:
        return 0
    return int(round(raw))


def decode(state: ChemicalState, now: float | None = None) -> dict[str, dict[str, int]]:
    """
    Snapshot current ChemicalState into decoder output.
    Pure / read-only: does not mutate state.
    """
    output: dict[str, dict[str, int]] = {}
    hour = _hour_of_day(state.current_time(now))

    for name, lvl in state.levels.items():
        p = CHEMICAL_PARAMS.get(name)
        if not p:
            continue

        norm_max = float(p.get("normalization_max", 10.0))
        combined = lvl.tonic + lvl.phasic
        norm_raw = max(0.0, combined / norm_max * 10.0)
        setpoint_raw = max(0.0, lvl.setpoint / norm_max * 10.0)
        target_val = lvl.setpoint + _circadian_offset(name, hour)
        target_raw = max(0.0, target_val / norm_max * 10.0)

        normalized = int(round(norm_raw))
        setpoint = int(round(setpoint_raw))
        gap = _quantize_delta(norm_raw - target_raw, _GAP_NOISE_FLOOR)

        prev = state.prev_normalized.get(name, norm_raw)
        rate = _quantize_delta(norm_raw - prev, _RATE_NOISE_FLOOR)

        is_core = name in _CORE
        if not is_core and abs(gap) < _gap_threshold(name):
            continue

        output[name] = {
            "normalized": normalized,
            "setpoint":   setpoint,
            "gap":        gap,
            "rate":       rate,
        }

    return output


def format_decoder_output(decoded: dict[str, dict[str, int]]) -> str:
    """Format decoder output as a readable table for logs / traces."""
    if not decoded:
        return "(no significant chemical activity)"
    lines = []
    for name, vals in sorted(decoded.items()):
        n = vals["normalized"]
        s = vals["setpoint"]
        g = vals["gap"]
        r = vals["rate"]
        gap_str = f"+{g}" if g >= 0 else str(g)
        rate_str = f"+{r}" if r >= 0 else str(r)
        lines.append(
            f"  {name:<16} normalized={n:>2}  setpoint={s:>2}  gap={gap_str:>3}  rate={rate_str:>3}"
        )
    return "\n".join(lines)
