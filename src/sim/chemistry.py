"""
Chemistry function — deterministic mapping from state-blind encoder appraisal
to:
  1. Class 1 fast neurotransmitter phasic deltas (positive spikes AND negative dips)
  2. Upstream neural drives (social_bonding, hedonic_comfort, social_pain, threat_load)
     that tick() integrates slowly into Class 2 peptides and Class 3 HPA stress.

Class 2/3 chemicals NEVER receive direct per-message spikes here.
All values live on the unified 0–10 physiological working scale.
"""
from __future__ import annotations

from .state import ChemicalState
from .params import (
    CHEMICAL_PARAMS,
    DRIVE_PARAMS,
    RELATIONAL_AXES,
    PFC_REGULATION_BASE,
    BIG5_GAIN_BIAS,
    BIG5_AXIS_BIAS,
    BIG5_DRIVE_BIAS,
    EVENT_GAIN,
    CHEMICAL_TOTAL_CAP_MULT,
)

_SALIENCE_FLOOR = 2  # axis values <= this are ignored

# Register-shift impulse (0–10 units), added after EVENT_GAIN so a real
# breakup or confession produces a felt adrenaline jolt while cold opens stay ~0.
_REGISTER_IMPULSE = {
    "epinephrine": 8.0,
    "norepinephrine": 5.5,
}
_STAKE_AXES = ("threat", "social_threat", "loss", "arousal", "romance", "bonding")


def stake_probability(relationship_modifier: float, turn_depth: int) -> float:
    """
    How likely this relational event is to matter (0.1–1.0).

    The relationship file is one prior (empty → stranger, 0.1). A live exchange
    is the other: a dozen turns in, a breakup is not a cold open even before
    memory/relationships/ has been compacted.
    """
    try:
        prior = float(relationship_modifier)
    except (TypeError, ValueError):
        prior = 0.1
    prior = max(0.1, min(1.0, prior))
    exchanges = max(0, int(turn_depth) - 1)
    density = min(1.0, exchanges / 12.0)
    live = 0.1 + 0.75 * density
    return round(max(prior, live), 3)


def _axis(encoder_output: dict, name: str) -> float:
    try:
        return max(0.0, min(10.0, float(encoder_output.get(name, 0) or 0)))
    except (TypeError, ValueError):
        return 0.0


def _register_impulse(
    chemical: str,
    encoder_output: dict,
    relationship_modifier: float,
    turn_depth: int,
) -> float:
    """Adrenaline/alertness burst for a real register shift (0–10 units)."""
    full = _REGISTER_IMPULSE.get(chemical)
    if not full:
        return 0.0
    if not encoder_output.get("register_shift"):
        return 0.0
    if not encoder_output.get("directed_at_mina", False):
        return 0.0
    magnitude = _axis(encoder_output, "expected_magnitude") / 10.0
    if magnitude < 0.3:
        return 0.0
    stake = max(_axis(encoder_output, axis) for axis in _STAKE_AXES) / 10.0
    if stake < 0.4:
        return 0.0
    probability = stake_probability(relationship_modifier, turn_depth)
    return full * magnitude * stake * probability


def _get_normalized(state: ChemicalState, chemical: str) -> float:
    lvl = state.levels.get(chemical)
    p = CHEMICAL_PARAMS.get(chemical)
    if not lvl or not p:
        return 0.0
    nm = float(p.get("normalization_max", 10.0))
    return max(0.0, (lvl.tonic + lvl.phasic) / nm * 10.0)


def apply_chemistry(
    encoder_output: dict,
    state: ChemicalState,
    big5: dict[str, float],
    relationship_modifier: float = 1.0,
    turn_depth: int = 0,
) -> dict[str, float]:
    """
    Apply encoder axis activations to Class 1 phasic levels and Class 2/3
    upstream neural drives. Mutates state in place.

    Returns {chemical: delta} (in 0–10 units) for non-trivial Class 1 shifts.
    """
    applied: dict[str, float] = {}
    effective_weights = _build_effective_weights(big5)
    salience = _axis(encoder_output, "salience")
    salience_scale = salience / 5.0
    stake_prob = stake_probability(relationship_modifier, turn_depth)
    directed = bool(encoder_output.get("directed_at_mina", True))
    # Action channel (*touches hand*, *slams door*) carries slightly higher
    # somatic punch than pure dialogue.
    channel_mult = 1.15 if str(encoder_output.get("channel", "")).lower() == "action" else 1.0

    # ── 1. Class 1 fast neurotransmitters ────────────────────────────────────
    for chem, p in CHEMICAL_PARAMS.items():
        if p["class"] != 1:
            continue
        weights = effective_weights.get(chem, p.get("axis_weights", {}))
        if not weights:
            continue

        raw_delta = 0.0
        for axis, weight in weights.items():
            axis_val = _axis(encoder_output, axis)
            if axis_val <= _SALIENCE_FLOOR:
                continue  # noise floor applies uniformly to both + and - axes
            # Relational axes scale with stake probability; physical/cognitive
            # axes (threat, novelty, reward, arousal, aversion) still register
            # with a stranger, just more strongly with someone who matters.
            if axis in RELATIONAL_AXES:
                axis_scale = stake_prob
            else:
                axis_scale = 0.50 + 0.50 * stake_prob
            raw_delta += axis_val * weight * axis_scale

        impulse = _register_impulse(
            chem, encoder_output, relationship_modifier, turn_depth
        )
        if abs(raw_delta) < 0.01 and impulse <= 0.0:
            continue

        raw_delta *= salience_scale * channel_mult * EVENT_GAIN
        raw_delta += impulse

        # PFC frontend regulation (subcortical dampening)
        raw_delta = _apply_pfc_regulation(raw_delta, p, big5)

        # Source-side negative feedback (headroom on positive spikes; floor on dips)
        current_norm = _get_normalized(state, chem)
        ceiling = float(p["feedback_ceiling"])
        if raw_delta > 0:
            headroom = max(0.0, ceiling - current_norm)
            if headroom <= 0:
                continue
            raw_delta *= headroom / ceiling
        else:
            # Soft braking as total approaches 0 so dips don't instantly slam floor
            if current_norm <= 0.3:
                continue
            raw_delta *= min(1.0, current_norm / max(1.0, float(p["tonic_setpoint"])))

        # Big 5 phasic gain
        raw_delta *= _compute_gain(chem, big5)

        lvl = state.levels.get(chem)
        if not lvl:
            continue

        # Receptor sensitivity modulates positive spikes
        if raw_delta > 0:
            raw_delta *= lvl.sensitivity

        before = lvl.phasic
        new_phasic = lvl.phasic + raw_delta
        # Allow negative phasic pauses/dips down to total >= 0.25 (never negative total)
        min_phasic = max(-lvl.tonic, 0.25 - lvl.tonic)
        max_total = float(p["normalization_max"]) * CHEMICAL_TOTAL_CAP_MULT
        max_phasic = max(0.0, max_total - lvl.tonic)
        lvl.phasic = max(min_phasic, min(max_phasic, new_phasic))

        actual = lvl.phasic - before
        if abs(actual) >= 0.01:
            applied[chem] = round(actual, 3)

        # Short-term dopamine RPE habituation: repeated big positive hits without
        # high novelty gradually blunt D2 responsiveness (recovers in tick Phase 9).
        if chem == "dopamine" and actual > 0.5:
            novelty = _axis(encoder_output, "novelty")
            if novelty < 5.0:
                lvl.sensitivity = max(0.65, lvl.sensitivity - 0.025 * actual)

    # ── 2. Upstream neural drives for Class 2 peptides & Class 3 HPA ─────────
    if salience > _SALIENCE_FLOOR:
        _apply_drives(
            encoder_output,
            state,
            big5,
            salience_scale=salience_scale,
            stake_prob=stake_prob,
            directed=directed,
            channel_mult=channel_mult,
        )

    return applied


def _apply_drives(
    encoder_output: dict,
    state: ChemicalState,
    big5: dict[str, float],
    *,
    salience_scale: float,
    stake_prob: float,
    directed: bool,
    channel_mult: float,
) -> None:
    """Excite decaying upstream neural drives (never spikes Class 2/3 directly)."""
    for dname, spec in DRIVE_PARAMS.items():
        weighted = 0.0
        for axis, weight in spec["axis_weights"].items():
            val = _axis(encoder_output, axis)
            if val <= _SALIENCE_FLOOR:
                continue
            if spec.get("relational") or axis in RELATIONAL_AXES:
                axis_scale = stake_prob
            else:
                axis_scale = 0.60 + 0.40 * stake_prob
            weighted += val * weight * axis_scale

        if weighted <= 0.01:
            continue

        dir_scale = 1.0 if (directed or not spec.get("directed_only")) else 0.45
        drive_bias = _compute_drive_bias(dname, big5)
        delta = weighted * float(spec["gain"]) * salience_scale * channel_mult * dir_scale * drive_bias

        cur = float(state.drives.get(dname, 0.0))
        # Diminishing headroom toward 10.0
        headroom = max(0.0, (10.0 - cur) / 10.0)
        state.drives[dname] = min(10.0, cur + delta * headroom)


def _apply_pfc_regulation(raw_delta: float, params: dict, big5: dict[str, float]) -> float:
    """Apply PFC frontend regulation. High N weakens it; high C modestly strengthens it."""
    reg_key = params.get("pfc_regulation", "none")
    base_factor = PFC_REGULATION_BASE.get(reg_key, 1.0)
    if base_factor >= 1.0:
        return raw_delta
    neuroticism = float(big5.get("neuroticism", 50.0))
    conscientiousness = float(big5.get("conscientiousness", 50.0))
    n_frac = neuroticism / 100.0
    c_mod = ((conscientiousness - 50.0) / 50.0) * 0.08  # ±8% regulatory edge
    effective_factor = base_factor + (1.0 - base_factor) * n_frac - c_mod
    effective_factor = max(0.25, min(1.0, effective_factor))
    return raw_delta * effective_factor


def _compute_gain(chemical: str, big5: dict[str, float]) -> float:
    gain = 1.0
    for trait, biases in BIG5_GAIN_BIAS.items():
        chem_bias = biases.get(chemical, 0.0)
        if chem_bias == 0.0:
            continue
        trait_val = float(big5.get(trait, 50.0))
        trait_frac = (trait_val - 50.0) / 50.0
        gain += chem_bias * trait_frac
    return max(0.1, gain)


def _compute_drive_bias(drive_name: str, big5: dict[str, float]) -> float:
    mult = 1.0
    for trait, biases in BIG5_DRIVE_BIAS.items():
        bias = biases.get(drive_name, 0.0)
        if bias == 0.0:
            continue
        trait_val = float(big5.get(trait, 50.0))
        trait_frac = (trait_val - 50.0) / 50.0
        mult += bias * trait_frac
    return max(0.3, mult)


def _build_effective_weights(big5: dict[str, float]) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for chem, p in CHEMICAL_PARAMS.items():
        base = dict(p.get("axis_weights", {}))
        if not base:
            continue
        for trait, chem_biases in BIG5_AXIS_BIAS.items():
            axis_biases = chem_biases.get(chem, {})
            if not axis_biases:
                continue
            trait_val = float(big5.get(trait, 50.0))
            trait_frac = (trait_val - 50.0) / 50.0
            for axis, scale in axis_biases.items():
                if axis in base:
                    base[axis] += base[axis] * scale * trait_frac
                else:
                    base[axis] = scale * trait_frac * 0.3
        result[chem] = base
    return result
