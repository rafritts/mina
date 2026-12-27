"""
Core 10 dynamics & migration tests:
  - Automatic migration of legacy v1 mixed-unit sim_state.json → v2 0–10 scale
  - Pure / side-effect-free decode() across repeated snapshot() calls
  - Virtual clock in sim.advance() walks circadian rhythms honestly
  - Negative phasic dips (insults / rejection lower serotonin below baseline)
  - Dopamine short-term habituation on repeated low-novelty reward
  - Live secretion_queue in gateway _build_state()
  - Big 5 agreeableness/neuroticism drive biases actively affect Class 2/3 curves
"""
from __future__ import annotations

import json
import os
import tempfile

from src.sim.chemistry import apply_chemistry
from src.sim.decoder import decode
from src.sim.params import CHEMICAL_PARAMS
from src.sim.sim import Sim
from src.sim.state import ChemicalState
from src.sim.tick import build_initial_state, tick, chemical_norm
from src.gateway.server import _build_state

BIG5 = {
    "openness": 72.0,
    "conscientiousness": 55.0,
    "extraversion": 48.0,
    "agreeableness": 68.0,
    "neuroticism": 65.0,
}


def test_legacy_v1_state_auto_migrates_to_0_10_scale():
    legacy = {
        "levels": {
            "dopamine": {"tonic": 8.0, "setpoint": 8.0, "phasic": 2.0, "sensitivity": 1.0},
            "cortisol": {"tonic": 250.0, "setpoint": 250.0, "phasic": 120.0, "sensitivity": 1.0},
            "oxytocin": {"tonic": 0.015, "setpoint": 0.015, "phasic": 0.06, "sensitivity": 1.0},
            "adenosine": {"tonic": 100.0, "setpoint": 100.0, "phasic": 200.0, "sensitivity": 1.0},
            # Dropped v1 chemicals should be ignored cleanly
            "glutamate": {"tonic": 2000.0, "setpoint": 2000.0, "phasic": 0.0, "sensitivity": 1.0},
            "estradiol": {"tonic": 0.18, "setpoint": 0.18, "phasic": 0.0, "sensitivity": 1.0},
        },
        "sleeping": False,
    }
    state = ChemicalState.from_dict(legacy)
    assert set(state.levels.keys()) == set(CHEMICAL_PARAMS.keys())
    assert abs(state.levels["dopamine"].tonic - 4.0) < 0.01
    assert abs(state.levels["dopamine"].phasic - 1.0) < 0.01
    assert abs(state.levels["cortisol"].tonic - (250.0 / 1200.0 * 10.0)) < 0.02
    assert abs(state.levels["oxytocin"].phasic - 2.0) < 0.01
    assert abs(state.levels["adenosine"].phasic - 4.0) < 0.01


def test_decode_is_pure_and_does_not_clobber_rate():
    state = build_initial_state(BIG5)
    tick(state, 10.0)
    # Apply a clear phasic spike after tick recorded prev_normalized
    state.levels["dopamine"].phasic = 2.5
    first = decode(state)
    second = decode(state)
    assert first["dopamine"]["rate"] >= 2
    assert second["dopamine"]["rate"] == first["dopamine"]["rate"]


def test_negative_phasic_dip_lowers_serotonin_below_baseline():
    state = build_initial_state(BIG5)
    before = chemical_norm(state, "serotonin")
    rejection = {
        "salience": 8, "threat": 0, "social_threat": 9, "reward": 0,
        "bonding": 0, "arousal": 5, "aversion": 5, "novelty": 2,
        "loss": 8, "romance": 0, "shame": 7, "expected_magnitude": 0,
        "directed_at_mina": True, "register_shift": False, "channel": "dialogue",
    }
    deltas = apply_chemistry(rejection, state, BIG5, relationship_modifier=1.0, turn_depth=15)
    after = chemical_norm(state, "serotonin")
    assert deltas.get("serotonin", 0.0) < -0.5
    assert state.levels["serotonin"].phasic < 0.0
    assert after < before - 0.5


def test_dopamine_habituates_on_repeated_low_novelty_praise():
    state = build_initial_state(BIG5)
    praise = {
        "salience": 7, "reward": 8, "bonding": 4, "novelty": 1, "arousal": 3,
        "threat": 0, "social_threat": 0, "loss": 0, "shame": 0, "aversion": 0,
        "romance": 0, "directed_at_mina": True, "register_shift": False,
        "expected_magnitude": 0, "channel": "dialogue",
    }
    for _ in range(5):
        apply_chemistry(praise, state, BIG5, relationship_modifier=1.0, turn_depth=15)
    assert state.levels["dopamine"].sensitivity < 0.95


def test_sim_advance_walks_virtual_circadian_clock():
    with tempfile.TemporaryDirectory() as d:
        s = Sim(big5=BIG5, state_file=os.path.join(d, "sim_state.json"))
        t0 = s.current_time()
        s.advance(12.0)
        t1 = s.current_time()
        assert abs((t1 - t0) - 12.0 * 3600.0) < 30.0


def test_big5_drive_biases_actually_differentiate_personalities():
    warm = {
        "salience": 7, "reward": 6, "bonding": 8, "romance": 3, "arousal": 4,
        "novelty": 2, "threat": 0, "social_threat": 0, "loss": 0,
        "shame": 0, "aversion": 0, "directed_at_mina": True,
        "register_shift": False, "expected_magnitude": 0, "channel": "dialogue",
    }
    high_a = dict(BIG5, agreeableness=95.0)
    low_a = dict(BIG5, agreeableness=15.0)
    s_hi = build_initial_state(high_a)
    s_lo = build_initial_state(low_a)
    apply_chemistry(warm, s_hi, high_a, relationship_modifier=1.0, turn_depth=15)
    apply_chemistry(warm, s_lo, low_a, relationship_modifier=1.0, turn_depth=15)
    assert s_hi.drives["social_bonding"] > s_lo.drives["social_bonding"]


def test_gateway_secretion_queue_reports_live_phasic_and_drives():
    with tempfile.TemporaryDirectory() as d:
        s = Sim(big5=BIG5, state_file=os.path.join(d, "sim_state.json"))
        s.apply_delta("dopamine", 2.0, source="test")
        s.apply_drive("social_bonding", 2.5, source="test")
        dto = _build_state(s)
        names = [entry["chemical"] for entry in dto["secretion_queue"]]
        assert "dopamine" in names
        assert "drive:social_bonding" in names
        assert "body_state" in dto and "prompt_block" in dto["body_state"]
