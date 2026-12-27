"""
params.py — centralized, data-only parameter table for Mina's Core 10 neurosim.

All chemicals live on a single unified 0–10 physiological working scale
(normalization_max = 10.0):
  0   = depleted / absent
  10  = natural physiological maximum (childbirth OT, acute trauma cortisol,
        near-death epinephrine, forced-sleep adenosine)
  >10 = reserved for pharmacological states

Core 10 — every variable here is actively driven, biologically distinct, and
wired into the interoceptive compiler. Additional chemicals (substance_p,
vasopressin, dynorphin, ghrelin, cycle hormones, etc.) are intentionally held
behind the Expansion Gate in docs/chemical_fidelity_tiers.md until a concrete
behavioral gap justifies adding them.

Groups:
  Monoamines (Class 1, fast NT)    : dopamine, serotonin, norepinephrine
  Acute peripheral (Class 1 spike) : epinephrine
  Bonding & comfort (Class 2 slow) : oxytocin, endorphins
  Stress cascade (Class 3 slow)    : crh, cortisol
  Sleep & clock (Class 2/3)        : adenosine, melatonin
"""
from __future__ import annotations

# ── Stability / control constants ─────────────────────────────────────────────

# Global scale on encoder → Class-1 deltas. One warm turn ≈ 0.5–1.5 units of DA.
EVENT_GAIN: float = 0.18

# Adenosine accumulation per 10s tick while awake (into phasic wake reservoir).
# 0.00105 / 10s → +6.0 units (resting 2.0 → sleep enter 8.0) in ~15.9 hours.
ADENOSINE_ACCUM_PER_TICK: float = 0.00105

# Auto-sleep thresholds on the 0–10 scale.
SLEEP_ENTER_ADENOSINE: float = 8.0      # fall asleep at/above this
SLEEP_WAKE_ADENOSINE: float = 3.0       # wake at/below this after min sleep
SLEEP_MIN_DURATION_S: float = 4 * 3600  # minimum continuous sleep (sim time)
SLEEP_CLEAR_HALF_LIFE_S: float = 4800.0 # ~80 min half-life while asleep

# Setpoint adaptation: downward rate is this fraction of upward rate.
SETPOINT_DOWN_SCALE: float = 0.10

# Tonic cannot be opponent-drained below this fraction of natural tonic_setpoint.
OPPONENT_TONIC_FLOOR_FRAC: float = 0.70

# Setpoint hard floor as fraction of natural tonic_setpoint.
SETPOINT_FLOOR_FRAC: float = 0.70

# Total (tonic + phasic) hard cap as multiple of normalization_max (10.0).
CHEMICAL_TOTAL_CAP_MULT: float = 1.0

# Legacy v1 normalization_max values for migrating older run/sim_state.json files
# from mixed nM/pg/mL scales onto the unified 0–10 scale.
LEGACY_NORM_MAX: dict[str, float] = {
    "dopamine": 20.0,
    "serotonin": 15.0,
    "norepinephrine": 20.0,
    "epinephrine": 5.0,
    "oxytocin": 0.30,
    "endorphins": 40.0,
    "crh": 200.0,
    "cortisol": 1200.0,
    "adenosine": 500.0,
    "melatonin": 250.0,
}


# ── Upstream neural drives (Class 2/3 event bridges) ──────────────────────────
#
# Peptides and stress hormones do not jump instantaneously on a single message,
# nor are they driven by generic dopamine. Specific perceptual pathways excite
# decaying upstream neural drives (minutes timescale), which tick() integrates
# smoothly into oxytocin, endorphins, and CRH → cortisol.
#
# Format per drive:
#   half_life_s   : exponential decay half-life in seconds
#   axis_weights  : encoder axes that excite this drive
#   relational    : if True, scales with stake_probability(rel_mod, turn_depth)
#   directed_only : if True, halved when directed_at_mina is False
#   gain          : scaling from weighted encoder axes into 0–10 drive space

DRIVE_PARAMS: dict[str, dict] = {
    "social_bonding": {
        "half_life_s": 300.0,   # 5 min sustained closeness window
        "relational": True,
        "directed_only": True,
        "gain": 0.38,
        "axis_weights": {
            "bonding": 0.75,
            "romance": 0.55,
        },
    },
    "hedonic_comfort": {
        "half_life_s": 300.0,   # 5 min liking/warmth window
        "relational": False,
        "directed_only": False,
        "gain": 0.32,
        "axis_weights": {
            "reward":  0.55,
            "bonding": 0.45,
            "romance": 0.30,
        },
    },
    "social_pain": {
        "half_life_s": 480.0,   # 8 min sting/withdrawal window
        "relational": True,
        "directed_only": True,
        "gain": 0.38,
        "axis_weights": {
            "social_threat": 0.65,
            "loss":          0.75,
            "shame":         0.55,
        },
    },
    "threat_load": {
        "half_life_s": 420.0,   # 7 min threat/stress pathway to PVN/CRH
        "relational": False,    # physical threat lands even from strangers
        "directed_only": False,
        "gain": 0.34,
        "axis_weights": {
            "threat":        0.85,
            "social_threat": 0.60,
            "loss":          0.55,
            "shame":         0.45,
            "aversion":      0.35,
        },
    },
}

# Encoder axes that require relational stake (strangers shouldn't hijack deep
# bonding/grief chemistry; physical threat/novelty/reward still register).
RELATIONAL_AXES: frozenset[str] = frozenset({
    "bonding",
    "romance",
    "social_threat",
    "loss",
    "shame",
})


# ── Drive → Class 2 peptide integration (run each tick) ──────────────────────
#
# Each tick: when drive > threshold, target.phasic accumulates smoothly (with
# autoreceptor headroom). Separate from Class 1 monoamines so trivia excitement
# never fabricates oxytocin and happy arousal never triggers stress cortisol.

DRIVE_ACCUMULATION: dict[str, dict] = {
    "oxytocin": {
        "drive": "social_bonding",
        "threshold": 0.5,
        "rate_per_tick": 0.024,  # ~10s tick; builds over 10–30m of real warmth
    },
    "endorphins": {
        "drive": "hedonic_comfort",
        "threshold": 0.7,
        "rate_per_tick": 0.018,  # slow liking/warmth glow
    },
}

# Social pain causes endogenous opioid withdrawal (endorphin dip) and softens
# active oxytocin surges.
SOCIAL_PAIN_EFFECTS: dict[str, float] = {
    "threshold": 0.7,
    "endorphin_drag_per_tick": 0.024,
    "oxytocin_drag_per_tick":  0.015,
    "endorphin_floor_frac":    0.55,  # allows genuine ache below resting floor
}


# ── HPA stress cascade (threat_load → CRH → cortisol) ────────────────────────
#
# CRH responds in minutes (anticipatory unease/dread).
# Cortisol follows with a 15–30 minute lag and clears with a ~90 min half-life.

HPA: dict[str, float] = {
    "crh_drive_threshold":     0.9,    # threat_load drive threshold (0–10)
    "crh_rise_per_tick":       0.042,  # per 10s tick per unit excess drive
    "cortisol_crh_threshold":  2.8,    # CRH total (0–10) needed to drive cortisol
    "cortisol_rise_per_tick":  0.015,  # slow HPA lag (~20–30m to climb)
}


# ── Opponent processes (run each tick, 0–10 units per 10s tick) ──────────────
#
# Format: (source_chemical, threshold_0_10, target_chemical, drag_per_tick)
# When source >= threshold, continuously pulls target down (phasic first, then
# tonic down to OPPONENT_TONIC_FLOOR_FRAC of natural setpoint).

OPPONENT_PROCESSES: list[tuple[str, float, str, float]] = [
    # Sustained stress suppresses warmth, mood stability, and comfort
    ("cortisol",   4.5, "oxytocin",       0.008),
    ("cortisol",   5.0, "serotonin",      0.008),
    ("cortisol",   4.5, "endorphins",     0.008),
    # Safe bonding warmth actively buffers acute stress / anxiety (oxytocin anxiolysis)
    ("oxytocin",   3.2, "crh",            0.016),
    ("oxytocin",   4.0, "cortisol",       0.006),
    # 5-HT ↔ DA mutual regulation (asymmetric)
    ("serotonin",  6.5, "dopamine",       0.006),
    ("dopamine",   7.5, "serotonin",      0.005),
    # Sleep pressure gently dulls drive and alertness
    ("adenosine",  6.0, "dopamine",       0.005),
    ("adenosine",  6.5, "norepinephrine", 0.005),
]


# ── Circadian rhythms (sinusoidal offset on the 0–10 scale) ──────────────────

CIRCADIAN: dict[str, dict[str, float]] = {
    "cortisol": {
        "peak_hour": 8.0,    # Cortisol Awakening Response (~8am peak, ~8pm trough)
        "amplitude": 1.4,    # ~3.6 morning vs ~0.8 evening around 2.2 setpoint
    },
    "melatonin": {
        "peak_hour": 2.0,    # Nocturnal peak ~2am, daytime floor ~0
        "amplitude": 3.2,
    },
    "serotonin": {
        "peak_hour": 12.0,   # Mild diurnal tone, peaks midday
        "amplitude": 0.4,
    },
}


# ── Big 5 personality biases (every entry is actively wired) ─────────────────
#
# Applied as: effective = base * (1 + trait_frac * scale)
# where trait_frac = (trait_value - 50) / 50  in [-1, +1].

BIG5_SETPOINT_BIAS: dict[str, dict[str, float]] = {
    "neuroticism": {
        "serotonin":      -0.25,  # lower mood stability baseline
        "cortisol":       +0.20,  # slightly higher resting HPA tone
        "crh":            +0.15,  # easier anticipatory tension
        "norepinephrine": +0.15,  # higher baseline vigilance
        "dopamine":       -0.08,
    },
    "extraversion": {
        "dopamine":   +0.20,
        "serotonin":  +0.08,
        "oxytocin":   +0.15,
    },
    "agreeableness": {
        "oxytocin":   +0.20,
        "serotonin":  +0.10,
    },
    "conscientiousness": {
        "serotonin":  +0.12,
        "cortisol":   -0.10,
    },
    "openness": {
        "dopamine":   +0.10,
    },
}

# Phasic gain bias on Class 1 neurotransmitters.
BIG5_GAIN_BIAS: dict[str, dict[str, float]] = {
    "neuroticism": {
        "norepinephrine": +0.30,
        "epinephrine":    +0.25,
        "serotonin":      -0.15,
    },
    "openness": {
        "dopamine":       +0.20,
    },
}

# Axis weight bias on Class 1 neurotransmitters.
BIG5_AXIS_BIAS: dict[str, dict[str, dict[str, float]]] = {
    "openness": {
        "dopamine": {"novelty": +0.25},
    },
    "neuroticism": {
        "norepinephrine": {"threat": +0.15, "social_threat": +0.20},
        "epinephrine":    {"threat": +0.20},
    },
}

# Upstream drive gain bias for Class 2/3 pathways (actually wired — not dead!).
BIG5_DRIVE_BIAS: dict[str, dict[str, float]] = {
    "agreeableness": {
        "social_bonding": +0.20,
    },
    "neuroticism": {
        "threat_load": +0.25,
        "social_pain": +0.25,
    },
    "conscientiousness": {
        "threat_load": -0.10,
    },
}


# ── PFC frontend regulation (subcortical dampening on Class 1) ───────────────
# Lower base factor = stronger top-down brake. High neuroticism weakens it;
# high conscientiousness modestly reinforces it.

PFC_REGULATION_BASE: dict[str, float] = {
    "none":     1.00,
    "weak":     0.85,  # dopamine
    "moderate": 0.65,  # serotonin
    "strong":   0.45,  # norepinephrine, epinephrine
}


# ── Core 10 chemical parameter table (unified 0–10 physiological scale) ──────

CHEMICAL_PARAMS: dict[str, dict] = {
    # ── CLASS 1: Fast neurotransmitters ────────────────────────────────────

    "dopamine": {
        "class": 1,
        "group": "monoamines",
        "role": "wanting, motivation, curiosity, reward prediction",
        "tonic_setpoint": 4.0,
        "normalization_max": 10.0,
        "phasic_half_life_s": 60.0,
        "tonic_decay_rate": 0.025,
        "setpoint_adapt_rate": 0.0005,
        "feedback_ceiling": 8.5,
        "pfc_regulation": "weak",
        "axis_weights": {
            "reward":   0.65,
            "novelty":  0.45,
            "romance":  0.30,
            "bonding":  0.15,
            "arousal":  0.10,
            "loss":    -0.25,
            "threat":  -0.08,
            "aversion":-0.15,
        },
    },

    "serotonin": {
        "class": 1,
        "group": "monoamines",
        "role": "mood stability, patience, emotional floor",
        "tonic_setpoint": 4.0,
        "normalization_max": 10.0,
        "phasic_half_life_s": 90.0,
        "tonic_decay_rate": 0.020,
        "setpoint_adapt_rate": 0.0003,
        "feedback_ceiling": 8.0,
        "pfc_regulation": "moderate",
        "circadian_driven": True,
        "axis_weights": {
            "reward":        0.38,
            "bonding":       0.32,
            "arousal":      -0.04,
            "loss":         -0.35,
            "social_threat":-0.28,
            "aversion":     -0.22,
            "shame":        -0.22,
        },
    },

    "norepinephrine": {
        "class": 1,
        "group": "monoamines",
        "role": "alertness, focus, vigilance (non-valenced arousal)",
        "tonic_setpoint": 2.0,
        "normalization_max": 10.0,
        "phasic_half_life_s": 45.0,
        "tonic_decay_rate": 0.030,
        "setpoint_adapt_rate": 0.0005,
        "feedback_ceiling": 8.0,
        "pfc_regulation": "strong",
        "axis_weights": {
            "arousal":       0.65,
            "threat":        0.60,
            "social_threat": 0.35,
            "novelty":       0.22,
            "romance":       0.18,
            "loss":          0.18,
        },
    },

    "epinephrine": {
        "class": 1,
        "group": "stress",
        "role": "acute peripheral adrenaline spike on high-stakes shifts",
        "tonic_setpoint": 0.6,
        "normalization_max": 10.0,
        "phasic_half_life_s": 120.0,
        "tonic_decay_rate": 0.040,
        "setpoint_adapt_rate": 0.0008,
        "feedback_ceiling": 7.5,
        "pfc_regulation": "strong",
        "axis_weights": {
            "threat":        0.75,
            "arousal":       0.30,
            "social_threat": 0.20,
            "romance":       0.15,
            "loss":          0.15,
        },
    },

    # ── CLASS 2: Slow peptides & homeostatic sleep pressure ────────────────

    "oxytocin": {
        "class": 2,
        "group": "bonding",
        "role": "social warmth, bonding, trust, anxiolysis",
        "tonic_setpoint": 0.8,
        "normalization_max": 10.0,
        "phasic_half_life_s": 600.0,
        "tonic_decay_rate": 0.010,
        "setpoint_adapt_rate": 0.0002,
        "feedback_ceiling": 8.0,
        "pfc_regulation": "none",
    },

    "endorphins": {
        "class": 2,
        "group": "bonding",
        "role": "hedonic comfort ('liking'), social pain buffer",
        "tonic_setpoint": 1.5,
        "normalization_max": 10.0,
        "phasic_half_life_s": 900.0,
        "tonic_decay_rate": 0.008,
        "setpoint_adapt_rate": 0.0001,
        "feedback_ceiling": 7.5,
        "pfc_regulation": "none",
    },

    "adenosine": {
        "class": 2,
        "group": "sleep",
        "role": "homeostatic sleep pressure (builds awake, clears asleep)",
        "tonic_setpoint": 2.0,
        "normalization_max": 10.0,
        "phasic_half_life_s": SLEEP_CLEAR_HALF_LIFE_S,
        "tonic_decay_rate": 0.003,
        "setpoint_adapt_rate": 0.00005,
        "feedback_ceiling": 9.5,
        "pfc_regulation": "none",
        "sleep_pressure": True,
    },

    # ── CLASS 3: Hormonal / circadian cascades ─────────────────────────────

    "crh": {
        "class": 3,
        "group": "stress",
        "role": "anticipatory unease / HPA cascade trigger",
        "tonic_setpoint": 1.5,
        "normalization_max": 10.0,
        "phasic_half_life_s": 600.0,
        "tonic_decay_rate": 0.015,
        "setpoint_adapt_rate": 0.0004,
        "feedback_ceiling": 7.0,
        "pfc_regulation": "none",
        "hpa_cascade": True,
    },

    "cortisol": {
        "class": 3,
        "group": "stress",
        "role": "sustained stress hangover, allostatic load, morning CAR",
        "tonic_setpoint": 2.2,
        "normalization_max": 10.0,
        "phasic_half_life_s": 5400.0,
        "tonic_decay_rate": 0.003,
        "setpoint_adapt_rate": 0.00005,
        "feedback_ceiling": 7.5,
        "pfc_regulation": "none",
        "circadian_driven": True,
        "hpa_target": True,
    },

    "melatonin": {
        "class": 3,
        "group": "sleep",
        "role": "circadian night phase signal (wind-down, not exhaustion)",
        "tonic_setpoint": 0.3,
        "normalization_max": 10.0,
        "phasic_half_life_s": 1800.0,
        "tonic_decay_rate": 0.005,
        "setpoint_adapt_rate": 0.00005,
        "feedback_ceiling": 9.0,
        "pfc_regulation": "none",
        "circadian_driven": True,
    },
}

CORE_CHEMICALS: tuple[str, ...] = tuple(CHEMICAL_PARAMS.keys())
