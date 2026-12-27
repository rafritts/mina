"""
Scenario tests for the deterministic Interoceptive Compiler and context-aware Insula.

Verifies that:
  - Baseline emits zero fake alarms / zero misleading numbers.
  - Trivia excitement lifts drive & sharpness without faking bonding or stress.
  - Sustained warm bonding builds social_pull (oxytocin + endorphins) cleanly.
  - Happy register shifts ("I love you") fire heart-pounding activation + warming
    momentum without triggering stress_load (CRH / cortisol).
  - Breakup / rejection produces immediate jolt + social pain (stung) → CRH
    anticipatory dread → lingering cortisol stress hangover.
  - Late-night melatonin quiet is never misclassified as crushing sleep pressure.
  - Insula safety guards enforce baseline and non-sleepy invariants.
"""
from __future__ import annotations

import time

from src.sim.chemistry import apply_chemistry
from src.sim.interoception import compile_body_state
from src.sim.tick import build_initial_state, tick
from src.brain.insula import _enforce_invariants

BIG5 = {
    "openness": 72.0,
    "conscientiousness": 30.0,
    "extraversion": 48.0,
    "agreeableness": 82.0,
    "neuroticism": 65.0,
}


def _local_ts(hour: int) -> float:
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, 0, 0, lt.tm_wday, lt.tm_yday, lt.tm_isdst))


def _settled_state(hour: int = 14):
    ts = _local_ts(hour)
    s = build_initial_state(BIG5)
    for _ in range(1200):
        tick(s, 10.0, sleeping=False, now=ts)
    s.levels["adenosine"].phasic = 0.5  # well rested (~2.5 total)
    return s, ts


def test_baseline_is_quiet_and_has_no_raw_unit_traps():
    s, ts = _settled_state(14)
    body = compile_body_state(s, BIG5, now=ts)
    assert body["posture"] == "baseline"
    assert body["ferocious_sleep_pressure"] is False
    assert "nM" not in body["prompt_block"]
    assert "unremarkable personal baseline" in body["prompt_block"].lower()


def test_trivia_lifts_drive_and_sharpness_without_bonding_or_stress():
    s, ts = _settled_state(14)
    trivia = {
        "salience": 8, "novelty": 8, "reward": 7, "arousal": 6,
        "bonding": 0, "romance": 0, "threat": 0, "social_threat": 0,
        "loss": 0, "shame": 0, "aversion": 0,
        "directed_at_mina": True, "register_shift": False,
        "expected_magnitude": 0, "channel": "dialogue",
    }
    apply_chemistry(trivia, s, BIG5, relationship_modifier=1.0, turn_depth=10)
    body = compile_body_state(s, BIG5, now=ts)
    assert body["axes"]["drive"]["state"] in ("engaged", "hooked")
    assert body["axes"]["activation"]["state"] in ("sharp", "wired")
    assert body["axes"]["social_pull"]["state"] == "open"
    assert body["axes"]["stress_load"]["state"] == "settled"

    # Even 10 minutes later, no fake oxytocin or cortisol should have accumulated
    for _ in range(60):
        tick(s, 10.0, now=ts)
    body_later = compile_body_state(s, BIG5, now=ts)
    assert body_later["axes"]["social_pull"]["state"] == "open"
    assert body_later["axes"]["stress_load"]["state"] == "settled"


def test_sustained_bonding_warms_social_pull_without_stress():
    s, ts = _settled_state(14)
    warm = {
        "salience": 7, "reward": 7, "bonding": 8, "romance": 4, "arousal": 4,
        "novelty": 3, "threat": 0, "social_threat": 0, "loss": 0,
        "shame": 0, "aversion": 0, "directed_at_mina": True,
        "register_shift": False, "expected_magnitude": 0, "channel": "dialogue",
    }
    for _ in range(8):
        apply_chemistry(warm, s, BIG5, relationship_modifier=1.0, turn_depth=15)
        for _ in range(12):
            tick(s, 10.0, now=ts)

    body = compile_body_state(s, BIG5, now=ts)
    assert body["axes"]["social_pull"]["state"] in ("warming", "deeply_warm")
    assert body["axes"]["stress_load"]["state"] == "settled"


def test_happy_confession_fires_heart_pounding_without_cortisol_hangover():
    s, ts = _settled_state(14)
    confess = {
        "salience": 9, "reward": 9, "bonding": 9, "romance": 9, "arousal": 8,
        "novelty": 6, "threat": 0, "social_threat": 0, "loss": 0,
        "shame": 0, "aversion": 0, "directed_at_mina": True,
        "register_shift": True, "expected_magnitude": 9, "channel": "dialogue",
    }
    apply_chemistry(confess, s, BIG5, relationship_modifier=0.1, turn_depth=20)
    immediate = compile_body_state(s, BIG5, now=ts)
    assert immediate["posture"] == "intense"
    assert immediate["axes"]["activation"]["state"] == "heart_pounding"
    assert immediate["axes"]["stress_load"]["state"] == "settled"
    assert any("warmth" in note.lower() for note in immediate["momentum"])

    # 20 minutes later: warming social pull, still zero stress load
    for _ in range(120):
        tick(s, 10.0, now=ts)
    later = compile_body_state(s, BIG5, now=ts)
    assert later["axes"]["social_pull"]["state"] in ("warming", "deeply_warm")
    assert later["axes"]["stress_load"]["state"] == "settled"


def test_breakup_arc_moves_from_jolt_to_crh_dread_to_cortisol_hangover():
    s, ts = _settled_state(14)
    breakup = {
        "salience": 9, "threat": 1, "social_threat": 9, "reward": 0,
        "bonding": 0, "arousal": 8, "aversion": 4, "novelty": 7,
        "loss": 9, "romance": 0, "shame": 6, "expected_magnitude": 9,
        "directed_at_mina": True, "register_shift": True, "channel": "dialogue",
    }
    apply_chemistry(breakup, s, BIG5, relationship_modifier=0.1, turn_depth=20)
    t0 = compile_body_state(s, BIG5, now=ts)
    assert t0["axes"]["activation"]["state"] == "heart_pounding"
    assert t0["axes"]["mood_floor"]["state"] in ("brittle", "raw")
    assert t0["axes"]["social_pull"]["state"] == "stung"

    # +10 min: immediate adrenaline cooled, CRH anticipatory dread + social ache active
    for _ in range(60):
        tick(s, 10.0, now=ts)
    t10 = compile_body_state(s, BIG5, now=ts)
    assert t10["axes"]["social_pull"]["state"] == "stung"
    assert t10["axes"]["stress_load"]["state"] in ("uneasy", "tense", "overloaded")

    # +20 more min (30 min total): cortisol stress hangover lingers
    for _ in range(120):
        tick(s, 10.0, now=ts)
    t30 = compile_body_state(s, BIG5, now=ts)
    assert t30["axes"]["stress_load"]["state"] in ("stress_hangover", "tense", "overloaded")


def test_late_night_melatonin_is_not_crushing_sleep_pressure():
    s, ts = _settled_state(2)
    body = compile_body_state(s, BIG5, now=ts)
    assert body["posture"] == "baseline"
    assert body["axes"]["body_clock"]["state"] == "late_night_quiet"
    assert body["ferocious_sleep_pressure"] is False

    # Now load real adenosine sleep pressure (7.8/10)
    s.levels["adenosine"].phasic = 5.8
    tired = compile_body_state(s, BIG5, now=ts)
    assert tired["axes"]["body_clock"]["state"] == "crushing_sleep_pressure"
    assert tired["ferocious_sleep_pressure"] is True


def test_insula_invariants_block_false_sleepiness_and_baseline_gloom():
    s, ts = _settled_state(2)
    body = compile_body_state(s, BIG5, now=ts)
    bad = {
        "dominant_affect": "drowsy",
        "valence": 34,
        "arousal": 22,
        "availability": "guarded",
        "emotional_summary": "You feel depleted and sleepy, fighting heavy lids.",
        "somatic": "Heavy lids.",
        "effort_budget": "minimal",
    }
    fixed = _enforce_invariants(bad, posture=body["posture"], body_state=body, legacy_decoder=None)
    assert fixed["dominant_affect"] == "calm"
    assert fixed["valence"] >= 50
    assert fixed["arousal"] >= 44
    assert fixed["availability"] == "open"
