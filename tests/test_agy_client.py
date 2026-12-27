"""
Unit tests for the headless Antigravity CLI (`agy`) + Gemini Helium LLM client.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from src.application.infra import client, token_stats


def _make_completed(stdout: str, stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(
        args=["agy"],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def test_llm_backend_defaults_to_agy(monkeypatch):
    monkeypatch.delenv("MINA_LLM_BACKEND", raising=False)
    monkeypatch.setattr(client, "load_config", lambda: {})
    assert client.llm_backend() == "agy"

    monkeypatch.setenv("MINA_LLM_BACKEND", "grok")
    assert client.llm_backend() == "grok"

    monkeypatch.setenv("MINA_LLM_BACKEND", "agy")
    assert client.llm_backend() == "agy"


def test_resolve_agy_model_maps_reasoning_effort_to_helium(monkeypatch):
    monkeypatch.delenv("MINA_AGY_MODEL", raising=False)
    monkeypatch.delenv("AGY_MODEL", raising=False)
    monkeypatch.setattr(client, "load_config", lambda: {})

    for effort in ("low", "medium", "high", "xhigh"):
        monkeypatch.setattr(client, "load_reasoning_effort", lambda e=effort: e)
        assert client.resolve_agy_model() == f"gemini-helium-{effort}"
        assert client.resolve_agy_model("gemini-helium") == f"gemini-helium-{effort}"
        assert client.resolve_agy_model("grok-4.3") == f"gemini-helium-{effort}"


def test_resolve_agy_model_overrides(monkeypatch):
    monkeypatch.setattr(client, "load_reasoning_effort", lambda: "medium")
    monkeypatch.setattr(client, "load_config", lambda: {})
    monkeypatch.delenv("MINA_AGY_MODEL", raising=False)
    monkeypatch.delenv("AGY_MODEL", raising=False)

    # Explicit caller slug wins over default effort
    assert client.resolve_agy_model("gemini-helium-high") == "gemini-helium-high"

    # config.json "model" overrides caller default
    monkeypatch.setattr(client, "load_config", lambda: {"model": "gemini-helium-xhigh"})
    assert client.resolve_agy_model("gemini-helium") == "gemini-helium-xhigh"

    # Env var beats config.json
    monkeypatch.setenv("AGY_MODEL", "gemini-helium-low")
    assert client.resolve_agy_model("gemini-helium-high") == "gemini-helium-low"

    # Bare "helium" env var normalizes with reasoning_effort
    monkeypatch.setenv("MINA_AGY_MODEL", "helium")
    assert client.resolve_agy_model() == "gemini-helium-medium"


def test_parse_agy_stream_output_ndjson_and_envelope():
    cid = "11111111-2222-3333-4444-555555555555"
    ndjson = "\n".join([
        json.dumps({"event": "init", "conversation_id": cid, "init": {"permission_mode": "strict"}}),
        json.dumps({"event": "step_update", "step_update": {"conversation_id": cid, "step_type": "agent_response", "text_delta": '{"ok": true}'}}),
        json.dumps({
            "event": "result",
            "result": {
                "conversation_id": cid,
                "status": "SUCCESS",
                "response": '{"ok": true}\n',
                "usage": {
                    "input_tokens": 1200,
                    "output_tokens": 35,
                    "thinking_tokens": 20,
                    "cache_read_tokens": 800,
                    "total_tokens": 1235,
                },
            },
        }),
    ])
    payload, parsed_cid = client.parse_agy_stream_output(ndjson)
    assert parsed_cid == cid
    assert payload["status"] == "SUCCESS"
    assert payload["response"] == '{"ok": true}\n'
    assert payload["usage"]["thinking_tokens"] == 20
    assert payload["usage"]["cache_read_tokens"] == 800

    # Also handles single --output-format json envelope
    single = json.dumps({
        "conversation_id": cid,
        "status": "SUCCESS",
        "response": "hello",
    })
    payload2, parsed_cid2 = client.parse_agy_stream_output(single)
    assert parsed_cid2 == cid
    assert payload2["response"] == "hello"


def test_usage_maps_agy_thinking_and_cache_tokens():
    u = client._Usage({
        "input_tokens": 10000,
        "output_tokens": 150,
        "thinking_tokens": 90,
        "cache_read_tokens": 7500,
        "total_tokens": 10150,
    })
    assert u.prompt_tokens == 10000
    assert u.completion_tokens == 150
    assert u.reasoning_tokens == 90
    assert u.cached_prompt_text_tokens == 7500
    assert u.total_tokens == 10150


def test_chat_create_json_object_skips_empty_schema_and_records_tokens(monkeypatch, tmp_path):
    monkeypatch.delenv("MINA_LLM_BACKEND", raising=False)
    monkeypatch.delenv("MINA_AGY_MODEL", raising=False)
    monkeypatch.delenv("AGY_MODEL", raising=False)
    monkeypatch.setenv("MINA_ONESHOT_CWD", str(tmp_path / "oneshot"))
    monkeypatch.setattr(client, "load_config", lambda: {"reasoning_effort": "low"})
    monkeypatch.setattr(client, "load_reasoning_effort", lambda: "low")
    monkeypatch.setattr(token_stats, "_STATS_FILE", tmp_path / "token_stats.json")
    token_stats.reset()

    cid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    calls: list[dict] = []

    def fake_run(args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        if len(args) >= 3 and args[1] == "conversations" and args[2] == "clean":
            return _make_completed("Deleted 1 conversation(s).")
        stream = "\n".join([
            json.dumps({"event": "init", "conversation_id": cid, "init": {"permission_mode": "strict"}}),
            json.dumps({
                "event": "result",
                "result": {
                    "conversation_id": cid,
                    "status": "SUCCESS",
                    "response": "```json\n{\"valence\": 0.5, \"arousal\": 0.3}\n```\n",
                    "usage": {
                        "input_tokens": 4000,
                        "output_tokens": 60,
                        "thinking_tokens": 25,
                        "cache_read_tokens": 3000,
                        "total_tokens": 4060,
                    },
                },
            }),
        ])
        return _make_completed(stream)

    monkeypatch.setattr(client.subprocess, "run", fake_run)

    resp = client.chat_create(
        model="gemini-helium",
        messages=[
            {"role": "system", "content": "Return valence and arousal JSON."},
            {"role": "user", "content": "Good morning!"},
        ],
        response_format={"type": "json_object"},
        call_label="encoder",
    )

    # Fences stripped cleanly for json_object callers
    assert json.loads(resp.choices[0].message.content) == {"valence": 0.5, "arousal": 0.3}
    assert resp.usage.prompt_tokens == 4000
    assert resp.usage.completion_tokens == 60
    assert resp.usage.reasoning_tokens == 25
    assert resp.usage.cached_prompt_text_tokens == 3000

    # Verify agy CLI invocation details
    assert len(calls) == 2  # 1 completion + 1 cleanup
    agy_args = calls[0]["args"]
    assert "--model" in agy_args
    assert agy_args[agy_args.index("--model") + 1] == "gemini-helium-low"
    assert "--input-format" in agy_args
    assert "--output-format" in agy_args
    assert "--disable-slash-commands" in agy_args
    assert "--json-schema" not in agy_args  # bare {"type":"object"} MUST NOT be passed!

    settings_json = json.loads(agy_args[agy_args.index("--settings") + 1])
    assert settings_json["toolPermission"] == "strict"
    assert settings_json["agentMode"] == ""
    assert settings_json["sharedServer"] == "off"
    assert "command(*)" in settings_json["permissions"]["deny"]
    assert "mcp(*)" in settings_json["permissions"]["deny"]

    # Prompt passed on stdin as NDJSON user event
    stdin_obj = json.loads(calls[0]["kwargs"]["input"].strip())
    assert stdin_obj["event"] == "user"
    assert "Good morning!" in stdin_obj["message"]["content"]

    # Ephemeral conversation cleaned up
    assert calls[1]["args"][1:] == ["conversations", "clean", "--yes", cid]

    # Token telemetry recorded under 'encoder'
    stats = token_stats.get()
    assert stats["by_label"]["encoder"] == {
        "input": 4000,
        "output": 60,
        "reasoning": 25,
        "cached": 3000,
    }


def test_chat_create_mouth_uses_schema_file_and_extracts_envelope(monkeypatch, tmp_path):
    monkeypatch.delenv("MINA_LLM_BACKEND", raising=False)
    monkeypatch.setenv("MINA_ONESHOT_CWD", str(tmp_path / "oneshot"))
    monkeypatch.setattr(client, "load_config", lambda: {"reasoning_effort": "high"})
    monkeypatch.setattr(client, "load_reasoning_effort", lambda: "high")
    monkeypatch.setattr(token_stats, "_STATS_FILE", tmp_path / "token_stats.json")
    token_stats.reset()

    cid = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    seen_schema: dict = {}
    schema_paths: list[Path] = []

    def fake_run(args, **kwargs):
        if len(args) >= 3 and args[1] == "conversations" and args[2] == "clean":
            return _make_completed("Deleted 1 conversation(s).")
        assert "--json-schema" in args
        schema_path = Path(args[args.index("--json-schema") + 1])
        schema_paths.append(schema_path)
        seen_schema.update(json.loads(schema_path.read_text(encoding="utf-8")))
        stream = json.dumps({
            "event": "result",
            "result": {
                "conversation_id": cid,
                "status": "SUCCESS",
                "response": "ignored duplicated text",
                "structured_output": {
                    "content": "Hey, I'm here.",
                    "tool_calls": [
                        {"name": "log_note", "arguments": {"text": "test", "priority": 2}}
                    ],
                    "scene_time": "late evening, living room",
                },
                "usage": {
                    "input_tokens": 6000,
                    "output_tokens": 110,
                    "thinking_tokens": 40,
                    "cache_read_tokens": 4500,
                    "total_tokens": 6110,
                },
            },
        })
        return _make_completed(stream)

    monkeypatch.setattr(client.subprocess, "run", fake_run)

    resp = client.chat_create(
        messages=[{"role": "user", "content": "hey mina"}],
        mouth=True,
        tools=[{"type": "function", "function": {"name": "log_note", "parameters": {}}}],
        call_label="mouth",
    )

    assert "properties" in seen_schema
    assert "tool_calls" in seen_schema["properties"]
    assert schema_paths and not schema_paths[0].exists()  # temp schema cleaned up

    msg = resp.choices[0].message
    assert msg.content == "Hey, I'm here."
    assert msg.mouth["scene_time"] == "late evening, living room"
    assert msg.tool_calls is not None
    assert len(msg.tool_calls) == 1
    assert msg.tool_calls[0].function.name == "log_note"
    assert json.loads(msg.tool_calls[0].function.arguments) == {"text": "test", "priority": 2}


def test_run_agy_oneshot_error_status_raises_and_still_cleans_conversation(monkeypatch, tmp_path):
    monkeypatch.setenv("MINA_ONESHOT_CWD", str(tmp_path / "oneshot"))
    monkeypatch.setattr(client, "load_config", lambda: {})
    monkeypatch.setattr(client, "load_reasoning_effort", lambda: "low")

    cid = "cccccccc-dddd-eeee-ffff-111111111111"
    cleaned: list[str] = []

    def fake_run(args, **kwargs):
        if len(args) >= 3 and args[1] == "conversations" and args[2] == "clean":
            cleaned.append(args[-1])
            return _make_completed("Deleted 1 conversation(s).")
        stream = "\n".join([
            json.dumps({"event": "init", "conversation_id": cid, "init": {}}),
            json.dumps({
                "event": "result",
                "result": {
                    "conversation_id": cid,
                    "status": "ERROR",
                    "response": "",
                    "error": "invalid model selection",
                },
            }),
        ])
        return _make_completed(stream, returncode=1)

    monkeypatch.setattr(client.subprocess, "run", fake_run)

    with pytest.raises(client.AgyCLIError, match="invalid model selection"):
        client.run_agy_oneshot("hello")

    assert cleaned == [cid]
