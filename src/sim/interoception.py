"""
Interoceptive Compiler — deterministic projection from ChemicalState → sparse,
pre-calibrated BodyState brief for the LLM pillars.

Why this exists:
  LLMs are poor at multi-variable numerical threshold math (reading normalized=1,
  gap=0 as "cold/depleted" or stacking ±1 rounding noise into melodrama), and
  excellent at turning concrete somatic/cognitive biases into realistic prose.

All calibration lives here in pure Python:
  - Continuous gap vs. circadian-adjusted personal setpoint (no int-rounding noise)
  - 6 orthogonal felt axes — silent at baseline, vocal only when genuinely shifted
  - Momentum / inertia notes (acute jolt vs. lingering hangover vs. chronic drift)
  - Concrete attention & effort tendencies modulated by Big 5

Zero raw concentrations are passed to the Insula; it receives clean body weather
ready to fuse with the incoming conversational context.
"""
from __future__ import annotations

from typing import Any

from .params import CHEMICAL_PARAMS, CIRCADIAN
from .state import ChemicalState
from .tick import _circadian_offset, _hour_of_day, biased_natural_setpoint


def _chem_metrics(state: ChemicalState, name: str, hour: float) -> dict[str, float]:
    lvl = state.levels.get(name)
    p = CHEMICAL_PARAMS.get(name)
    if not lvl or not p:
        return {
            "norm": 0.0,
            "setpoint": 0.0,
            "target": 0.0,
            "gap": 0.0,
            "phasic": 0.0,
            "tonic": 0.0,
            "sensitivity": 1.0,
            "rate": 0.0,
        }
    nm = float(p.get("normalization_max", 10.0))
    scale = 10.0 / nm if nm > 0 else 1.0
    combined = max(0.0, lvl.tonic + lvl.phasic)
    norm = combined * scale
    setpoint = max(0.0, lvl.setpoint * scale)
    target = max(0.0, (lvl.setpoint + _circadian_offset(name, hour)) * scale)
    prev = float(state.prev_normalized.get(name, norm))
    return {
        "norm": norm,
        "setpoint": setpoint,
        "target": target,
        "gap": norm - target,
        "phasic": lvl.phasic * scale,
        "tonic": lvl.tonic * scale,
        "sensitivity": float(lvl.sensitivity),
        "rate": norm - prev,
    }


def compile_body_state(
    state: ChemicalState,
    big5: dict[str, float],
    now: float | None = None,
) -> dict[str, Any]:
    """
    Deterministically compile ChemicalState + Big 5 into a sparse, calibrated
    BodyState structure plus a compact `prompt_block` for the Insula.
    """
    eff_now = state.current_time(now)
    hour = _hour_of_day(eff_now)

    m = {name: _chem_metrics(state, name, hour) for name in CHEMICAL_PARAMS}
    drives = {k: float(state.drives.get(k, 0.0) or 0.0) for k in state.drives}

    n_val = float(big5.get("neuroticism", 50.0))
    c_val = float(big5.get("conscientiousness", 50.0))
    e_val = float(big5.get("extraversion", 50.0))

    da = m["dopamine"]
    ht = m["serotonin"]
    ne = m["norepinephrine"]
    epi = m["epinephrine"]
    ot = m["oxytocin"]
    end = m["endorphins"]
    crh = m["crh"]
    cort = m["cortisol"]
    ade = m["adenosine"]
    mel = m["melatonin"]

    social_pain = drives.get("social_pain", 0.0)
    social_bonding = drives.get("social_bonding", 0.0)
    threat_load = drives.get("threat_load", 0.0)

    # ── 1. Activation (non-valenced physical/mental rev) ─────────────────────
    fatigue_drag = max(0.0, ade["norm"] - 6.0) * 0.85
    act_score = ne["gap"] * 0.85 + epi["gap"] * 0.90 - fatigue_drag
    if epi["gap"] >= 3.5 or act_score >= 4.5:
        activation = {
            "state": "heart_pounding",
            "intensity": 3,
            "score": round(act_score, 2),
            "cue": "Sharp physical rush — pulse hammering, hyper-present, impossible to ignore.",
        }
    elif act_score >= 2.2 or epi["gap"] >= 2.0:
        activation = {
            "state": "wired",
            "intensity": 2,
            "score": round(act_score, 2),
            "cue": "Heightened physical edge — mind running fast, keyed up.",
        }
    elif act_score >= 1.1:
        activation = {
            "state": "sharp",
            "intensity": 1,
            "score": round(act_score, 2),
            "cue": "Crisp alertness and focus; locked in.",
        }
    elif act_score <= -2.2:
        activation = {
            "state": "sluggish",
            "intensity": 2,
            "score": round(act_score, 2),
            "cue": "Body and focus feel slow and heavy; mental effort feels sticky.",
        }
    elif act_score <= -1.1:
        activation = {
            "state": "low_key",
            "intensity": 1,
            "score": round(act_score, 2),
            "cue": "Relaxed, low physical urgency.",
        }
    else:
        activation = {"state": "calm_alert", "intensity": 0, "score": round(act_score, 2), "cue": ""}

    # ── 2. Mood floor (stability / fuse length / hedonic ground) ─────────────
    # High neuroticism makes negative mood gaps feel sharper (without inventing
    # gloom at baseline).
    n_neg_mult = 1.0 + max(0.0, (n_val - 50.0) / 50.0) * 0.25
    raw_mood = ht["gap"] * 0.85 + end["gap"] * 0.55 - max(0.0, cort["gap"] - 1.5) * 0.35
    mood_score = raw_mood * n_neg_mult if raw_mood < 0 else raw_mood

    if mood_score <= -2.5:
        mood_floor = {
            "state": "raw",
            "intensity": 3,
            "score": round(mood_score, 2),
            "cue": "Emotional floor feels thin and exposed; friction hits hard and patience is short.",
        }
    elif mood_score <= -1.1:
        mood_floor = {
            "state": "brittle",
            "intensity": 2 if mood_score <= -1.8 else 1,
            "score": round(mood_score, 2),
            "cue": "Slightly off-keel with a shorter fuse than usual; easier to bruise or irritate.",
        }
    elif mood_score >= 2.6:
        mood_floor = {
            "state": "buoyant",
            "intensity": 2,
            "score": round(mood_score, 2),
            "cue": "Deeply settled, warm, and resilient; minor friction bounces right off.",
        }
    elif mood_score >= 1.1:
        mood_floor = {
            "state": "steady_warm",
            "intensity": 1,
            "score": round(mood_score, 2),
            "cue": "Noticeably lighter and steadier than usual.",
        }
    else:
        mood_floor = {"state": "steady", "intensity": 0, "score": round(mood_score, 2), "cue": ""}

    # ── 3. Drive (wanting / curiosity / motivational pull) ───────────────────
    drive_score = da["gap"]
    if drive_score >= 3.0:
        drive_axis = {
            "state": "hooked",
            "intensity": 3,
            "score": round(drive_score, 2),
            "cue": "Strong forward pull — eager, restless, reluctant to let the thread go.",
        }
    elif drive_score >= 1.1:
        drive_axis = {
            "state": "engaged",
            "intensity": 1 if drive_score < 2.0 else 2,
            "score": round(drive_score, 2),
            "cue": "Pulled in and genuinely curious; leaning toward what is happening.",
        }
    elif drive_score <= -2.2:
        drive_axis = {
            "state": "flat",
            "intensity": 2,
            "score": round(drive_score, 2),
            "cue": "Low motivational pull; hard to muster enthusiasm or chase threads.",
        }
    elif drive_score <= -1.1:
        drive_axis = {
            "state": "muted",
            "intensity": 1,
            "score": round(drive_score, 2),
            "cue": "Unhurried and lightly detached; not strongly chasing anything.",
        }
    else:
        drive_axis = {"state": "baseline", "intensity": 0, "score": round(drive_score, 2), "cue": ""}

    # ── 4. Social pull (warmth / attachment vs. interpersonal sting) ─────────
    e_warm_mult = 1.0 + ((e_val - 50.0) / 50.0) * 0.15
    warm_component = (ot["gap"] * 0.90 + max(0.0, end["gap"]) * 0.30) * e_warm_mult
    hurt_component = max(0.0, -end["gap"]) * 1.10 + max(0.0, social_pain - 0.8) * 0.45
    social_score = warm_component - hurt_component

    if hurt_component >= 1.1 and social_score <= -0.9:
        social_pull = {
            "state": "stung",
            "intensity": 3 if hurt_component >= 2.2 else 2,
            "score": round(social_score, 2),
            "cue": "Interpersonal sting / hollow ache — protective walls want to come up.",
        }
    elif social_score <= -1.1:
        social_pull = {
            "state": "guarded",
            "intensity": 1,
            "score": round(social_score, 2),
            "cue": "Slightly pulled back and cool; less inclined to soften.",
        }
    elif social_score >= 3.2:
        social_pull = {
            "state": "deeply_warm",
            "intensity": 3,
            "score": round(social_score, 2),
            "cue": "Strong closeness and trust warmth; defenses lowered, drawn toward them.",
        }
    elif social_score >= 1.2:
        social_pull = {
            "state": "warming",
            "intensity": 2 if social_score >= 2.2 else 1,
            "score": round(social_score, 2),
            "cue": "Genuine social warmth and ease; leaning closer.",
        }
    else:
        social_pull = {"state": "open", "intensity": 0, "score": round(social_score, 2), "cue": ""}

    # ── 5. Stress load (anticipatory CRH vs. lingering cortisol hangover) ────
    stress_score = max(crh["gap"], cort["gap"]) + max(0.0, threat_load - 1.2) * 0.25
    if cort["gap"] >= 3.5 or crh["gap"] >= 3.5:
        stress_load = {
            "state": "overloaded",
            "intensity": 3,
            "score": round(stress_score, 2),
            "cue": "Heavy stress load — braced, narrow bandwidth, harder to feel safe.",
        }
    elif crh["gap"] >= 1.4 and cort["gap"] < 1.5:
        stress_load = {
            "state": "uneasy",
            "intensity": 2 if crh["gap"] >= 2.4 else 1,
            "score": round(stress_score, 2),
            "cue": "Anticipatory tension — a prickly 'something is wrong' edge rising now.",
        }
    elif cort["gap"] >= 1.5 and crh["gap"] < 1.4:
        stress_load = {
            "state": "stress_hangover",
            "intensity": 2 if cort["gap"] >= 2.5 else 1,
            "score": round(stress_score, 2),
            "cue": "Carrying lingering stress residue from earlier — still hasn't fully unwound.",
        }
    elif stress_score >= 1.3:
        stress_load = {
            "state": "tense",
            "intensity": 2 if stress_score >= 2.3 else 1,
            "score": round(stress_score, 2),
            "cue": "Elevated background stress; slightly coiled and scanning.",
        }
    else:
        stress_load = {"state": "settled", "intensity": 0, "score": round(stress_score, 2), "cue": ""}

    # ── 6. Body clock / sleep pressure (strictly separating tiredness vs night)
    if state.sleeping:
        body_clock = {
            "state": "sleeping",
            "intensity": 3,
            "score": round(ade["norm"], 2),
            "cue": "Currently asleep (or barely half-roused).",
        }
    elif ade["norm"] >= 7.5:
        body_clock = {
            "state": "crushing_sleep_pressure",
            "intensity": 3,
            "score": round(ade["norm"], 2),
            "cue": "Ferocious sleep pressure — eyelids heavy, thoughts slipping, genuinely needs sleep.",
        }
    elif ade["norm"] >= 6.0:
        body_clock = {
            "state": "tired",
            "intensity": 2,
            "score": round(ade["norm"], 2),
            "cue": "Noticeably tired from long wakefulness; lower patience for heavy conversation.",
        }
    elif mel["norm"] >= 2.2:
        body_clock = {
            "state": "late_night_quiet",
            "intensity": 0,  # ambient circadian texture — NOT a mood/sleep crisis
            "score": round(mel["norm"], 2),
            "cue": "Late-night circadian quiet (NOT exhausted — awake enough to talk, just softer and more inward).",
        }
    else:
        body_clock = {"state": "awake", "intensity": 0, "score": round(ade["norm"], 2), "cue": ""}

    axes = {
        "activation": activation,
        "mood_floor": mood_floor,
        "drive": drive_axis,
        "social_pull": social_pull,
        "stress_load": stress_load,
        "body_clock": body_clock,
    }

    # ── Overall posture ──────────────────────────────────────────────────────
    max_intensity = max(a["intensity"] for a in axes.values())
    if max_intensity == 0:
        posture = "baseline"
    elif max_intensity == 1:
        posture = "mild_shift"
    elif max_intensity == 2:
        posture = "clear_shift"
    else:
        posture = "intense"

    # ── Temporal momentum / inertia notes ────────────────────────────────────
    momentum: list[str] = []
    if epi["phasic"] >= 2.5 or ne["phasic"] >= 2.5:
        momentum.append("An acute physical jolt just landed moments ago.")
    if cort["gap"] >= 1.6 and threat_load < 0.8:
        momentum.append("Stress residue is lingering from something earlier even if the immediate spike cooled.")
    if social_bonding >= 1.5 and ot["gap"] < 3.0:
        momentum.append("Warmth is actively building over the last few minutes.")
    if da["sensitivity"] < 0.88:
        momentum.append("Mild novelty fatigue — repeated similar hits are landing a bit flatter.")

    for name in ("dopamine", "serotonin", "oxytocin"):
        if name in CIRCADIAN:
            continue
        nat = biased_natural_setpoint(name, big5)
        diff = m[name]["setpoint"] - nat
        if diff <= -1.0:
            momentum.append(f"Chronic baseline for {name} has been dragged down over time.")
        elif diff >= 1.2:
            momentum.append(f"Chronic baseline for {name} is elevated from sustained recent experience.")

    # ── Concrete behavioral / cognitive biases ───────────────────────────────
    biases: list[str] = []
    if posture == "baseline":
        biases.append("Ordinary resting presence: available, unforced, neither performing energy nor gloom.")
    else:
        if stress_load["intensity"] >= 2 or social_pull["state"] == "stung":
            biases.append("Attention snags on dismissal, subtext, or inconsistency; less willing to give the benefit of the doubt.")
        elif drive_axis["intensity"] >= 2:
            biases.append("Attention latches onto the interesting thread; inclined to lean in, push back, or ask a real question.")
        elif social_pull["intensity"] >= 2:
            biases.append("Attention softens toward closeness and tone; easier to drop sharpness.")

        if body_clock["state"] in ("crushing_sleep_pressure", "tired"):
            biases.append("Low conversational effort budget — shorter replies, less patience for small talk.")
        elif mood_floor["state"] in ("raw", "brittle"):
            biases.append("Shorter fuse; small friction registers louder than usual.")

    # Personality modulation on expression / permeability (only note when active)
    if posture != "baseline":
        if n_val >= 60 and c_val <= 45:
            biases.append("Low containment (higher N, lower C): what she feels leaks noticeably into tone and phrasing.")
        elif c_val >= 65:
            biases.append("Higher composure (high C): she feels it internally, but decides carefully how much to show.")

    # ── Compact plain-text brief for Insula prompt ───────────────────────────
    prompt_lines = [f"Posture: {posture}"]
    active_axes = [
        (k, a) for k, a in axes.items()
        if a["cue"] and (a["intensity"] > 0 or k == "body_clock")
    ]
    if not active_axes:
        prompt_lines.append("Body state: Steady, unremarkable personal baseline. Calm-alert, socially open, awake, no acute spikes or background pressure.")
    else:
        prompt_lines.append("Active body signals (omitted dimensions are at normal baseline):")
        for k, a in active_axes:
            label = k.replace("_", " ")
            prompt_lines.append(f"  - {label} [{a['state']}]: {a['cue']}")

    if momentum:
        prompt_lines.append("Momentum:")
        for note in momentum:
            prompt_lines.append(f"  - {note}")

    if biases:
        prompt_lines.append("Behavioral physics:")
        for b in biases:
            prompt_lines.append(f"  - {b}")

    return {
        "posture": posture,
        "max_intensity": max_intensity,
        "sleeping": state.sleeping,
        "ferocious_sleep_pressure": bool(ade["norm"] >= 7.5 or state.sleeping),
        "axes": axes,
        "momentum": momentum,
        "behavioral_biases": biases,
        "prompt_block": "\n".join(prompt_lines),
    }
