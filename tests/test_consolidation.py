"""
Tests for memory consolidation persistence, relationship cold-start bootstrap,
and token_stats telemetry.
"""
from __future__ import annotations

import json
import os
import time
from types import SimpleNamespace

from src.hippocampus import hippocampus as hip
from src.application.infra import token_stats


def test_apply_consolidation_persists_rag_and_kag_and_blocks_traversal(monkeypatch, tmp_path):
    kag_dir = tmp_path / "kag"
    monkeypatch.setattr(hip, "KAG_DIR", str(kag_dir))

    rag_calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(hip, "rag_add", lambda text, meta=None: rag_calls.append((text, meta or {})))

    result = {
        "reflection_summary": "A quiet late-night talk shifted things.",
        "rag_entries": [
            {"text": "He stayed up until 2am talking about his mom.", "metadata": {"importance": "high"}},
            {"text": "", "metadata": {}},
        ],
        "kag_updates": {
            "REFLECTION.md": "Didn't expect to feel that steady afterward.",
            "PENDING.md": "Ask how the call went.",
            "KNOWLEDGE/ryan_work.md": "Lead engineer, builds agentic systems.",
            "KNOWLEDGE/../escape.md": "SHOULD NOT BE WRITTEN",
            "KNOWLEDGE/null_file.md": None,
        },
        "followups": [],
    }

    summary = hip.apply_consolidation(result)
    assert summary["rag_written"] == 1
    assert len(rag_calls) == 1
    assert rag_calls[0][0] == "He stayed up until 2am talking about his mom."
    assert rag_calls[0][1]["type"] == "episodic"

    assert "REFLECTION.md" in summary["kag_written"]
    assert "PENDING.md" in summary["kag_written"]
    assert "KNOWLEDGE/ryan_work.md" in summary["kag_written"]
    assert not any("escape" in k for k in summary["kag_written"])

    assert "Didn't expect to feel that steady afterward." in (kag_dir / "REFLECTION.md").read_text()
    assert "Ask how the call went." in (kag_dir / "PENDING.md").read_text()
    assert "Lead engineer" in (kag_dir / "KNOWLEDGE" / "ryan_work.md").read_text()
    assert not (kag_dir / "escape.md").exists()


def test_consolidate_skips_llm_when_no_new_conversation(monkeypatch, tmp_path):
    monkeypatch.setattr(hip, "RUN_DIR", str(tmp_path))
    monkeypatch.setattr(hip, "CONSOLIDATION_STATE_FILE", str(tmp_path / "consolidation_state.json"))

    called = {"n": 0}
    monkeypatch.setattr(hip, "chat_create", lambda **kw: called.__setitem__("n", called["n"] + 1))

    res = hip.consolidate("kag")
    assert res.get("skipped") is True
    assert called["n"] == 0


def test_relationship_cold_start_bootstraps_after_six_messages(monkeypatch, tmp_path):
    rel_dir = tmp_path / "relationships"
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr(hip, "RELATIONSHIP_DIR", str(rel_dir))
    monkeypatch.setattr(hip, "RUN_DIR", str(run_dir))

    # Write 6 recent conversation messages
    conv_file = run_dir / "conversation-2026-12-27.jsonl"
    now = time.time()
    with open(conv_file, "w") as f:
        for i in range(6):
            role = "user" if i % 2 == 0 else "assistant"
            f.write(json.dumps({"role": role, "content": f"message {i}", "ts": now + i}) + "\n")

    fake_out = (
        "> He feels easy to talk to and genuinely attentive.\n\n"
        "bonding: 1\nsecurity: 1\nanticipation: 1\ntension: 0\nwarmth: 1\nvigilance: 0\n"
    )
    monkeypatch.setattr(
        hip,
        "_run_relationship_llm",
        lambda sys_p, usr_p: hip._parse_relationship_output(fake_out),
    )

    assert hip.get_relationship_modifier("ryan") == 0.1
    hip.consolidate_relationship("ryan")
    assert (rel_dir / "ryan.md").is_file()
    # Trust = bonding(1) + warmth(1) + security(1) = +3 → modifier ~0.775 (> 0.1!)
    assert hip.get_relationship_modifier("ryan") > 0.7


def test_build_kag_context_can_exclude_duplicate_identity(monkeypatch, tmp_path):
    id_dir = tmp_path / "identity"
    kag_dir = tmp_path / "kag"
    rel_dir = tmp_path / "rel"
    id_dir.mkdir()
    kag_dir.mkdir()
    rel_dir.mkdir()
    (id_dir / "MINA.md").write_text("UNIQUE_IDENTITY_SENTINEL")
    (kag_dir / "REFLECTION.md").write_text("A diary note.")

    monkeypatch.setattr(hip, "IDENTITY_DIR", str(id_dir))
    monkeypatch.setattr(hip, "KAG_DIR", str(kag_dir))
    monkeypatch.setattr(hip, "RELATIONSHIP_DIR", str(rel_dir))

    with_id = hip.build_kag_context(include_identity=True)
    without_id = hip.build_kag_context(include_identity=False)
    assert "UNIQUE_IDENTITY_SENTINEL" in with_id
    assert "UNIQUE_IDENTITY_SENTINEL" not in without_id
    assert "A diary note." in without_id


def test_token_stats_records_and_rolls_turns(monkeypatch, tmp_path):
    stats_file = tmp_path / "token_stats.json"
    monkeypatch.setattr(token_stats, "_STATS_FILE", stats_file)
    token_stats.reset()

    resp = SimpleNamespace(
        usage=SimpleNamespace(
            prompt_tokens=1200,
            completion_tokens=180,
            reasoning_tokens=40,
            cached_prompt_text_tokens=300,
        )
    )
    token_stats.record_response("encoder", resp)
    token_stats.record_response("mouth", resp)
    token_stats.increment_turns()

    data = token_stats.get()
    assert data["turns"] == 1
    assert data["total_input"] == 2400
    assert data["total_output"] == 360
    assert data["total_cached"] == 600
    assert data["by_label"]["encoder"]["input"] == 1200
    assert data["by_label"]["mouth"]["output"] == 180
