"""
Unit & protocol tests for Mina's MCP server (`src/mcp/server.py`).

Tests tool execution with a mocked MinaClient AND verifies real stdio MCP
JSON-RPC handshake (`initialize` → `tools/list`) with zero stdout pollution.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from src.mcp.server import MinaClient, build_server


class _FakeMinaClient(MinaClient):
    def __init__(self) -> None:
        super().__init__("http://fake-mina:5100")
        self.calls: list[tuple[str, str, Any]] = []
        self._poll_count = 0

    def request_json(self, method: str, path: str, body: dict | None = None, *, timeout: float = 30.0) -> Any:
        self.calls.append((method, path, body))
        if method == "POST" and path == "/api/turn":
            return {"ok": True, "turn_id": "t-123", "status": "running", "accepted": True}
        if method == "GET" and path == "/api/turn":
            self._poll_count += 1
            if self._poll_count == 1:
                return {"status": "running", "turn_id": "t-123"}
            return {"status": "idle", "turn_id": "t-123", "error": None}
        if method == "GET" and path == "/api/context":
            return {
                "reply": "Yeah, I'm here. What's on your mind?",
                "skipped": False,
                "body_state": {"posture": "baseline"},
                "insula": {
                    "dominant_affect": "calm",
                    "valence": 54,
                    "arousal": 49,
                    "effort_budget": "normal",
                    "availability": "open",
                    "somatic": "Relaxed and steady.",
                },
                "pfc": {
                    "approach": "sincere",
                    "tone": "direct, easy",
                    "internal_reaction": "Nothing urgent, just checking in.",
                },
                "scene": {"scene_time": "late evening at home"},
            }
        if method == "GET" and path == "/api/state":
            return {
                "sleeping": False,
                "body_state": {
                    "posture": "baseline",
                    "prompt_block": "Posture: baseline\nBody state: Steady.",
                },
                "chemicals": {
                    "dopamine": {"value": 4.0, "gap": 0.0, "label": "BASELINE"},
                },
                "second_order": {"energy": 58.0, "mood_valence": 55.0},
                "third_order": {"anxiety": 18.0},
                "secretion_queue": [
                    {"chemical": "dopamine", "remaining": 0.8, "rate_per_sim_hour": 33.2}
                ],
            }
        if method == "GET" and path == "/api/chat-store":
            return {
                "messages": [
                    {"role": "user", "content": "Hey Mina"},
                    {"role": "assistant", "content": "Yeah, I'm here. What's on your mind?"},
                ]
            }
        if method == "PATCH" and path == "/api/state":
            return {"ok": True, "updated": list((body or {}).keys())}
        return {}

    def request_text(self, path: str, *, timeout: float = 30.0) -> str:
        self.calls.append(("GET_TEXT", path, None))
        return "# Mina context assembly\n\n- **reply:** Yeah, I'm here.\n"


def test_talk_to_mina_and_state_tools():
    fake = _FakeMinaClient()
    server = build_server(fake)

    async def _run():
        tools = await server.list_tools()
        names = {t.name for t in tools}
        assert "talk_to_mina" in names
        assert "get_mina_state" in names
        assert "get_last_turn_trace" in names
        assert "get_chat_history" in names
        assert "set_mina_chemistry" in names

        # Plain talk returns Mina's voice without leaking internal monologue
        res_plain = await server.call_tool("talk_to_mina", {"message": "Hey Mina"})
        text_plain = res_plain.content[0].text
        assert "Yeah, I'm here." in text_plain
        assert "Internal reaction:" not in text_plain

        # With include_mind=True, appends mind summary
        fake._poll_count = 0
        res_mind = await server.call_tool(
            "talk_to_mina", {"message": "Hey Mina", "include_mind": True}
        )
        text_mind = res_mind.content[0].text
        assert "Yeah, I'm here." in text_mind
        assert "Internal reaction:" in text_mind
        assert "Body posture: baseline" in text_mind

        # Live state report
        state_res = await server.call_tool("get_mina_state", {})
        state_txt = state_res.content[0].text
        assert "posture=baseline" in state_txt
        assert "dopamine" in state_txt
        assert "Active phasic / drives" in state_txt

        # Chat history
        hist_res = await server.call_tool("get_chat_history", {"limit": 5})
        assert "USER: Hey Mina" in hist_res.content[0].text

    asyncio.run(_run())


def test_stdio_mcp_handshake_clean_jsonrpc():
    """Spawn the real stdio server and perform initialize + tools/list."""
    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen(
        [sys.executable, "-m", "src.mcp.server"],
        cwd=str(repo_root),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin and proc.stdout
    try:
        init_req = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        }) + "\n"
        inited_notif = json.dumps({
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {},
        }) + "\n"
        list_req = json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {},
        }) + "\n"

        proc.stdin.write(init_req + inited_notif + list_req)
        proc.stdin.flush()

        line1 = proc.stdout.readline()
        line2 = proc.stdout.readline()
        resp1 = json.loads(line1)
        resp2 = json.loads(line2)

        assert resp1["id"] == 1
        assert resp1["result"]["serverInfo"]["name"] == "mina"
        assert resp2["id"] == 2
        tool_names = {t["name"] for t in resp2["result"]["tools"]}
        assert "talk_to_mina" in tool_names
        assert "get_mina_state" in tool_names
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
