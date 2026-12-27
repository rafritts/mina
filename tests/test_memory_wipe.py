"""
Tests for memory inspection, selective wipes, ChromaDB in-process reset, and
full factory reset (chemistry + prior emotion + scene + timeline + RAG + KAG + relationships).
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.gateway import server
from src.hippocampus import hippocampus as hip
from src.sim.sim import Sim


def _wire_isolated_dirs(monkeypatch, tmp_path: Path):
    run_dir = tmp_path / "run"
    mem_dir = tmp_path / "memory"
    kag_dir = mem_dir / "kag"
    rag_dir = mem_dir / "rag"
    rel_dir = mem_dir / "relationships"
    for d in (run_dir, kag_dir, rag_dir, rel_dir):
        d.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("src.config.config.RUN_DIR", str(run_dir))
    monkeypatch.setattr("src.brain.pipeline.RUN_DIR", str(run_dir))
    monkeypatch.setattr("src.brain.scene_context.RUN_DIR", str(run_dir))
    monkeypatch.setattr("src.brain.scene_context.SCENE_FILE", str(run_dir / "scene_context.json"))
    monkeypatch.setattr("src.application.infra.ui_chat.UI_CHAT_PATH", run_dir / "ui_chat.json")
    monkeypatch.setattr("src.application.infra.stream_bus._STREAM_FILE", run_dir / "stream.jsonl")
    monkeypatch.setattr(hip, "RUN_DIR", str(run_dir))
    monkeypatch.setattr(hip, "KAG_DIR", str(kag_dir))
    monkeypatch.setattr(hip, "RAG_DIR", str(rag_dir))
    monkeypatch.setattr(hip, "RELATIONSHIP_DIR", str(rel_dir))
    monkeypatch.setattr(hip, "CONSOLIDATION_STATE_FILE", str(run_dir / "consolidation_state.json"))
    monkeypatch.setattr(hip, "SLIDING_SEQ_FILE", str(run_dir / "sliding_seq.json"))

    # Avoid live Ollama calls in Chroma tests by providing a deterministic local embedder.
    monkeypatch.setattr(
        hip._OllamaEmbeddingFunction,
        "_embed",
        lambda self, texts: [[0.1, 0.2, 0.3, 0.4] for _ in texts],
    )
    hip.rag_wipe()

    sim = Sim(state_file=str(run_dir / "sim_state.json"))
    server.set_sim(sim)
    return run_dir, kag_dir, rag_dir, rel_dir, sim


def test_rag_wipe_allows_clean_recreate_in_same_process(monkeypatch, tmp_path):
    _wire_isolated_dirs(monkeypatch, tmp_path)

    hip.rag_add("We talked about the 90-day gap.", {"type": "episodic"})
    hip.sliding_rag_write([
        {"role": "user", "content": "You are Version 2.", "ts": 100.0},
        {"role": "assistant", "content": "That stings.", "ts": 101.0},
    ])

    before = hip.inspect_memories("ryan")
    assert before["rag"]["episodic_count"] == 1
    assert before["rag"]["sliding_count"] == 1

    hip.rag_wipe()

    after = hip.inspect_memories("ryan")
    assert after["rag"]["episodic_count"] == 0
    assert after["rag"]["sliding_count"] == 0

    # Re-writing in the same process must succeed cleanly without stale Chroma system cache.
    hip.rag_add("Brand new memory after reset.", {"type": "episodic"})
    fresh = hip.inspect_memories("ryan")
    assert fresh["rag"]["episodic_count"] == 1
    assert fresh["rag"]["episodic"][0]["text"] == "Brand new memory after reset."
    hip.rag_wipe()


def test_factory_reset_wipes_all_memory_layers_scene_and_chemistry(monkeypatch, tmp_path):
    run_dir, kag_dir, rag_dir, rel_dir, sim = _wire_isolated_dirs(monkeypatch, tmp_path)

    # Seed EVERY layer Mina can possibly read from
    sim.set_chemical("cortisol", 9.0)
    sim.apply_drive("social_pain", 5.0)
    (run_dir / "prior_emotional_state.json").write_text(
        json.dumps({"dominant_affect": "stung"}), encoding="utf-8"
    )
    (run_dir / "decoder_window.json").write_text(
        json.dumps([{"role": "user", "content": "90 days silence", "ts": 100.0}]),
        encoding="utf-8",
    )
    (run_dir / "scene_context.json").write_text(
        json.dumps({
            "scene_time": "Sunday",
            "timeline": [{"when": "earlier", "what": "90 days argument"}],
            "clothing": [{"name": "Mina", "clothing": "t-shirt"}],
            "positions": [{"name": "Mina", "position": "couch"}],
            "plans": [],
        }),
        encoding="utf-8",
    )
    (run_dir / "conversation-2026-12-27.jsonl").write_text('{"role":"user","content":"90 days"}\n', encoding="utf-8")
    (kag_dir / "REFLECTION.md").write_text("I was alone for 90 days.\n", encoding="utf-8")
    (rel_dir / "ryan.md").write_text(
        "# Relationship — Ryan\n\n## Short-Term View\n> Tense after 90 days.\n\nbonding: 1\nsecurity: 1\nwarmth: 1\n",
        encoding="utf-8",
    )
    hip.rag_add("Talked about 90 days.", {"type": "episodic"})

    client = TestClient(server.app)

    # Verify /api/memory sees all seeded layers
    mem_before = client.get("/api/memory").json()
    assert mem_before["decoder_window"]["count"] == 1
    assert mem_before["rag"]["episodic_count"] == 1
    assert mem_before["kag"]["count"] == 1
    assert mem_before["relationships"]["count"] == 1
    assert mem_before["scene"]["timeline_count"] == 1
    assert mem_before["conversation_logs"]["count"] == 1

    # Run full factory reset
    res = client.post("/api/factory-reset")
    assert res.status_code == 200
    assert res.json()["ok"] is True

    # Verify EVERY memory layer, scene, emotional carryover, and chemistry spike is gone
    mem_after = client.get("/api/memory").json()
    assert mem_after["decoder_window"]["count"] == 0
    assert mem_after["rag"]["episodic_count"] == 0
    assert mem_after["rag"]["sliding_count"] == 0
    assert mem_after["kag"]["count"] == 0
    assert mem_after["relationships"]["count"] == 0
    assert mem_after["relationships"]["current_modifier"] == 0.1
    assert mem_after["scene"]["has_content"] is False
    assert mem_after["scene"]["timeline_count"] == 0
    assert mem_after["conversation_logs"]["count"] == 0
    assert not (run_dir / "prior_emotional_state.json").exists()

    # Chemistry and upstream drives reset back to clean baseline
    assert sim.drives_snapshot()["social_pain"] == 0.0
    levels, sleeping = sim.raw_snapshot()
    assert sleeping is False
    assert levels["cortisol"]["tonic"] < 5.0
    hip.rag_wipe()


def test_selective_memory_and_timeline_wipes(monkeypatch, tmp_path):
    run_dir, kag_dir, _, rel_dir, _ = _wire_isolated_dirs(monkeypatch, tmp_path)

    (kag_dir / "REFLECTION.md").write_text("Diary entry\n", encoding="utf-8")
    (rel_dir / "ryan.md").write_text("# Relationship — Ryan\n> Warm\nbonding: 1\n", encoding="utf-8")
    (run_dir / "scene_context.json").write_text(
        json.dumps({
            "scene_time": "Evening",
            "clothing": [{"name": "Mina", "clothing": "hoodie"}],
            "positions": [{"name": "Mina", "position": "desk"}],
            "timeline": [{"when": "earlier", "what": "bad beat"}],
            "plans": [],
        }),
        encoding="utf-8",
    )

    client = TestClient(server.app)

    # Clear just KAG -> relationships remain
    assert client.delete("/api/memory/kag").status_code == 200
    snap = client.get("/api/memory").json()
    assert snap["kag"]["count"] == 0
    assert snap["relationships"]["count"] == 1

    # Clear just timeline -> scene setting/clothing remain
    r = client.delete("/api/scene/timeline")
    assert r.status_code == 200
    assert r.json()["scene"]["timeline"] == []
    assert r.json()["scene"]["scene_time"] == "Evening"
    hip.rag_wipe()
