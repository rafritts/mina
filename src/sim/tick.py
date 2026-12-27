"""
Tick — continuous chemical dynamics run every 10 seconds on the 0–10 scale.

Handles:
  - Recording pre-tick levels for honest rate calculation (pure decoder!)
  - Phasic decay (both positive spikes and negative dips decay toward 0)
  - Tonic approach to circadian-adjusted setpoint
  - Asymmetric setpoint adaptation (circadian chems skipped to avoid ratchet)
  - Upstream neural drive decay & Class 2 peptide integration (oxytocin, endorphins)
  - Social-pain opioid withdrawal (endorphin dip)
  - Two-stage HPA cascade (threat_load → CRH → cortisol)
  - Opponent processes (including oxytocin anxiolysis & cortisol drag)
  - Adenosine sleep pressure buildup/clearance
  - Slow Class-4 receptor sensitivity adaptation

The tick is state-in, state-out. Sim owns the lock and background thread.
"""
from __future__ import annotations

import math
import time

from .state import ChemicalState, ChemicalLevel
from .params import (
    CHEMICAL_PARAMS,
    DRIVE_PARAMS,
    DRIVE_ACCUMULATION,
    SOCIAL_PAIN_EFFECTS,
    OPPONENT_PROCESSES,
    HPA,
    CIRCADIAN,
    ADENOSINE_ACCUM_PER_TICK,
    SLEEP_CLEAR_HALF_LIFE_S,
    SETPOINT_DOWN_SCALE,
    OPPONENT_TONIC_FLOOR_FRAC,
    SETPOINT_FLOOR_FRAC,
    CHEMICAL_TOTAL_CAP_MULT,
)


def _normalized(level: ChemicalLevel, params: dict) -> float:
    """Compute 0–10 level (tonic + phasic, clamped >= 0)."""
    combined = level.tonic + level.phasic
    nm = float(params.get("normalization_max", 10.0))
    raw = combined / nm * 10.0 if nm > 0 else combined
    return max(0.0, raw)


def _hour_of_day(now: float) -> float:
    lt = time.localtime(now)
    return lt.tm_hour + lt.tm_min / 60.0


def _circadian_offset(chemical: str, hour: float) -> float:
    """Sinusoidal circadian offset on the 0–10 scale. Zero if not circadian-driven."""
    c = CIRCADIAN.get(chemical)
    if not c:
        return 0.0
    peak = c["peak_hour"]
    amp = c["amplitude"]
    phase = 2.0 * math.pi * (hour - peak) / 24.0
    return amp * math.cos(phase)


def _cap_total(lvl: ChemicalLevel, p: dict) -> None:
    """Cap tonic + phasic at normalization_max * CHEMICAL_TOTAL_CAP_MULT."""
    max_total = float(p["normalization_max"]) * CHEMICAL_TOTAL_CAP_MULT
    excess = (lvl.tonic + lvl.phasic) - max_total
    if excess <= 0:
        return
    if lvl.phasic >= excess:
        lvl.phasic -= excess
    else:
        excess -= max(0.0, lvl.phasic)
        lvl.phasic = min(0.0, lvl.phasic)
        floor = float(p["tonic_setpoint"]) * OPPONENT_TONIC_FLOOR_FRAC
        lvl.tonic = max(floor, lvl.tonic - excess)


def _headroom_scale(lvl: ChemicalLevel, p: dict) -> float:
    """Autoreceptor source-side negative feedback multiplier in [0, 1]."""
    norm = _normalized(lvl, p)
    ceiling = float(p.get("feedback_ceiling", 8.5))
    if ceiling <= 0:
        return 1.0
    return max(0.0, (ceiling - norm) / ceiling)


def tick(
    state: ChemicalState,
    dt: float,
    sleeping: bool = False,
    now: float | None = None,
) -> ChemicalState:
    """
    Advance all chemical dynamics by dt seconds.
    Mutates state in place and returns it.
    """
    eff_now = state.current_time(now)
    hour = _hour_of_day(eff_now)

    levels = state.levels
    params = CHEMICAL_PARAMS
    tick_scale = dt / 10.0

    # Snapshot pre-tick levels for both cross-chemical rules and decoder rate.
    norm_snapshot: dict[str, float] = {}
    for name, lvl in levels.items():
        p = params.get(name)
        if p:
            norm_snapshot[name] = _normalized(lvl, p)
    state.prev_normalized = dict(norm_snapshot)

    # Ensure drive keys exist
    for dname in DRIVE_PARAMS:
        state.drives.setdefault(dname, 0.0)

    # ── Phase 1: Phasic decay (spikes AND negative dips decay toward 0) ──────
    for name, lvl in levels.items():
        p = params.get(name)
        if not p or lvl.phasic == 0.0:
            continue
        if name == "adenosine":
            continue  # handled exclusively in Phase 7
        hl = float(p["phasic_half_life_s"])
        if sleeping and p["class"] == 1:
            hl *= 0.5
        lvl.phasic *= 0.5 ** (dt / hl)
        if abs(lvl.phasic) < 1e-4:
            lvl.phasic = 0.0

    # ── Phase 2: Tonic approach to circadian-adjusted setpoint ───────────────
    for name, lvl in levels.items():
        p = params.get(name)
        if not p:
            continue
        rate = float(p["tonic_decay_rate"])
        target = max(0.0, lvl.setpoint + _circadian_offset(name, hour))
        gap = target - lvl.tonic
        lvl.tonic += gap * min(1.0, rate * tick_scale)

    # ── Phase 3: Setpoint adaptation (asymmetric; skip CIRCADIAN chems) ──────
    for name, lvl in levels.items():
        p = params.get(name)
        if not p or name in CIRCADIAN:
            continue
        adapt_rate = float(p["setpoint_adapt_rate"])
        gap = lvl.tonic - lvl.setpoint
        if gap < 0:
            adapt_rate *= SETPOINT_DOWN_SCALE
        lvl.setpoint += gap * min(1.0, adapt_rate * tick_scale)

    # ── Phase 4: Class 2 peptide integration from upstream neural drives ─────
    for target_chem, spec in DRIVE_ACCUMULATION.items():
        lvl = levels.get(target_chem)
        p = params.get(target_chem)
        if not lvl or not p:
            continue
        drive_val = state.drives.get(spec["drive"], 0.0)
        if drive_val > spec["threshold"]:
            excess = drive_val - spec["threshold"]
            gain = _headroom_scale(lvl, p) * lvl.sensitivity
            lvl.phasic += spec["rate_per_tick"] * excess * tick_scale * gain
            _cap_total(lvl, p)

    # Social pain → endogenous opioid withdrawal (endorphin dip) + OT dampening
    pain_val = state.drives.get("social_pain", 0.0)
    if pain_val > SOCIAL_PAIN_EFFECTS["threshold"]:
        excess = pain_val - SOCIAL_PAIN_EFFECTS["threshold"]
        end_lvl = levels.get("endorphins")
        if end_lvl:
            end_p = params["endorphins"]
            drag = SOCIAL_PAIN_EFFECTS["endorphin_drag_per_tick"] * excess * tick_scale
            floor_total = float(end_p["tonic_setpoint"]) * SOCIAL_PAIN_EFFECTS["endorphin_floor_frac"]
            new_total = max(floor_total, (end_lvl.tonic + end_lvl.phasic) - drag)
            end_lvl.phasic = new_total - end_lvl.tonic
        ot_lvl = levels.get("oxytocin")
        if ot_lvl and ot_lvl.phasic > 0:
            ot_drag = SOCIAL_PAIN_EFFECTS["oxytocin_drag_per_tick"] * excess * tick_scale
            ot_lvl.phasic = max(0.0, ot_lvl.phasic - ot_drag)

    # ── Phase 5: Two-stage HPA cascade (threat_load → CRH → cortisol) ────────
    threat_val = state.drives.get("threat_load", 0.0)
    crh_lvl = levels.get("crh")
    if crh_lvl and threat_val > HPA["crh_drive_threshold"]:
        excess = threat_val - HPA["crh_drive_threshold"]
        crh_p = params["crh"]
        gain = _headroom_scale(crh_lvl, crh_p) * crh_lvl.sensitivity
        crh_lvl.phasic += HPA["crh_rise_per_tick"] * excess * tick_scale * gain
        _cap_total(crh_lvl, crh_p)

    crh_norm = _normalized(crh_lvl, params["crh"]) if crh_lvl else 0.0
    cort_lvl = levels.get("cortisol")
    if cort_lvl and crh_norm > HPA["cortisol_crh_threshold"]:
        excess = crh_norm - HPA["cortisol_crh_threshold"]
        cort_p = params["cortisol"]
        gain = _headroom_scale(cort_lvl, cort_p) * cort_lvl.sensitivity
        cort_lvl.phasic += HPA["cortisol_rise_per_tick"] * excess * tick_scale * gain
        _cap_total(cort_lvl, cort_p)

    # Decay upstream drives smoothly after integration
    for dname, dspec in DRIVE_PARAMS.items():
        val = state.drives.get(dname, 0.0)
        if val <= 0.0:
            continue
        hl = float(dspec["half_life_s"])
        if sleeping:
            hl *= 0.5
        val *= 0.5 ** (dt / hl)
        state.drives[dname] = 0.0 if val < 1e-4 else val

    # ── Phase 6: Opponent processes ──────────────────────────────────────────
    for src_name, threshold, tgt_name, drag_rate in OPPONENT_PROCESSES:
        src_norm = min(10.0, norm_snapshot.get(src_name, 0.0))
        if src_norm < threshold:
            continue
        tgt_lvl = levels.get(tgt_name)
        p_tgt = params.get(tgt_name)
        if not tgt_lvl or not p_tgt:
            continue
        tonic_floor = float(p_tgt["tonic_setpoint"]) * OPPONENT_TONIC_FLOOR_FRAC
        drag = drag_rate * tick_scale * (src_norm - threshold)
        if tgt_lvl.phasic >= drag:
            tgt_lvl.phasic -= drag
        elif tgt_lvl.phasic > 0:
            remaining = drag - tgt_lvl.phasic
            tgt_lvl.phasic = 0.0
            tgt_lvl.tonic = max(tonic_floor, tgt_lvl.tonic - remaining)
        else:
            tgt_lvl.tonic = max(tonic_floor, tgt_lvl.tonic - drag)

    # ── Phase 7: Adenosine sleep pressure ────────────────────────────────────
    ade_lvl = levels.get("adenosine")
    if ade_lvl:
        ade_p = params["adenosine"]
        if sleeping:
            ade_lvl.phasic *= 0.5 ** (dt / SLEEP_CLEAR_HALF_LIFE_S)
            if abs(ade_lvl.phasic) < 1e-4:
                ade_lvl.phasic = 0.0
            gap = float(ade_p["tonic_setpoint"]) - ade_lvl.tonic
            ade_lvl.tonic += gap * min(1.0, 0.02 * tick_scale)
        else:
            ade_lvl.phasic += ADENOSINE_ACCUM_PER_TICK * tick_scale
            _cap_total(ade_lvl, ade_p)

    # ── Phase 8: Floors, caps, non-negativity ────────────────────────────────
    for name, lvl in levels.items():
        p = params.get(name)
        if p:
            min_setpoint = float(p["tonic_setpoint"]) * SETPOINT_FLOOR_FRAC
            lvl.setpoint = max(min_setpoint, lvl.setpoint)
            _cap_total(lvl, p)
        lvl.tonic = max(0.0, lvl.tonic)
        # Allow negative phasic dips, but total (tonic + phasic) never goes < 0
        if lvl.tonic + lvl.phasic < 0.0:
            lvl.phasic = -lvl.tonic
        lvl.sensitivity = max(0.3, min(1.5, lvl.sensitivity))

    # ── Phase 9: Slow Class-4 receptor sensitivity adaptation ────────────────
    for name, lvl in levels.items():
        p = params.get(name)
        if not p:
            continue
        norm = _normalized(lvl, p)
        gap = norm - lvl.setpoint
        target_sens = 1.0
        if norm > 6.5 and gap > 2.0:
            target_sens = 0.80
        elif norm < 1.5 and gap < -1.5:
            target_sens = 1.15
        # Recovery toward 1.0 is slightly faster than chronic drift so short-term
        # DA habituation wears off over ~15–20 minutes of quiet.
        rate = 0.004 if abs(lvl.sensitivity - 1.0) > 0.01 and target_sens == 1.0 else 0.0005
        lvl.sensitivity += (target_sens - lvl.sensitivity) * min(1.0, rate * tick_scale)

    state.last_updated = eff_now
    return state


def biased_natural_setpoint(name: str, big5: dict[str, float]) -> float:
    """Natural tonic_setpoint (0–10) with Big 5 biases applied."""
    from .params import BIG5_SETPOINT_BIAS

    p = CHEMICAL_PARAMS.get(name)
    if not p:
        return 0.0
    setpoint = float(p["tonic_setpoint"])
    for trait, biases in BIG5_SETPOINT_BIAS.items():
        scale = biases.get(name)
        if scale is None:
            continue
        trait_val = big5.get(trait, 50.0)
        trait_frac = (trait_val - 50.0) / 50.0
        setpoint += setpoint * scale * trait_frac
    return max(0.1, setpoint)


def build_initial_state(big5: dict[str, float]) -> ChemicalState:
    """Initialize ChemicalState on the 0–10 scale from CHEMICAL_PARAMS + Big 5."""
    levels: dict[str, ChemicalLevel] = {}
    for name in CHEMICAL_PARAMS:
        base = biased_natural_setpoint(name, big5)
        levels[name] = ChemicalLevel(
            tonic=base,
            setpoint=base,
            phasic=0.0,
            sensitivity=1.0,
        )
    drives = {name: 0.0 for name in DRIVE_PARAMS}
    return ChemicalState(
        levels=levels,
        drives=drives,
        last_updated=time.time(),
        clock_offset_s=0.0,
        prev_normalized={},
        sleeping=False,
        sleep_elapsed_s=0.0,
    )


def chemical_norm(state: ChemicalState, name: str) -> float:
    """0–10 level for a chemical (helper for auto-sleep, compiler, etc.)."""
    lvl = state.levels.get(name)
    p = CHEMICAL_PARAMS.get(name)
    if not lvl or not p:
        return 0.0
    return _normalized(lvl, p)
