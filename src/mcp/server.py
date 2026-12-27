"""
Mina MCP Server — stdio Model Context Protocol server for talking to Mina
and inspecting/driving her Core-10 neurosim over HTTP (:5100).

Run directly:
    .venv/bin/python -m src.mcp.server

Environment:
    MINA_BACKEND_URL  (default: http://127.0.0.1:5100)
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from mcp.server.mcpserver import MCPServer


DEFAULT_BACKEND_URL = "http://127.0.0.1:5100"


class MinaBackendError(RuntimeError):
    """Raised when Mina's local HTTP gateway cannot be reached or returns an error."""


class MinaClient:
    """Thin HTTP client for Mina's FastAPI gateway (:5100)."""

    def __init__(self, base_url: str | None = None) -> None:
        raw = base_url or os.getenv("MINA_BACKEND_URL") or DEFAULT_BACKEND_URL
        self.base_url = raw.rstrip("/")

    def request_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 30.0,
    ) -> Any:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace").strip()
            try:
                parsed = json.loads(detail)
                if isinstance(parsed, dict) and parsed.get("error"):
                    detail = str(parsed["error"])
            except json.JSONDecodeError:
                pass
            raise MinaBackendError(f"HTTP {e.code} on {method} {path}: {detail}") from e
        except urllib.error.URLError as e:
            raise MinaBackendError(
                f"Cannot reach Mina backend at {self.base_url} ({e.reason}). "
                f"Make sure the daemon is running (`mina start`)."
            ) from e

    def request_text(self, path: str, *, timeout: float = 30.0) -> str:
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, headers={"Accept": "text/markdown, text/plain"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace").strip()
            raise MinaBackendError(f"HTTP {e.code} on GET {path}: {detail}") from e
        except urllib.error.URLError as e:
            raise MinaBackendError(
                f"Cannot reach Mina backend at {self.base_url} ({e.reason}). "
                f"Make sure the daemon is running (`mina start`)."
            ) from e


def _format_state_report(state: dict[str, Any]) -> str:
    lines: list[str] = []
    sleeping = bool(state.get("sleeping"))
    body = state.get("body_state") or {}
    posture = body.get("posture") or "unknown"
    lines.append(f"Consciousness: {'sleeping' if sleeping else 'awake'} · posture={posture}")

    prompt_block = (body.get("prompt_block") or "").strip()
    if prompt_block:
        lines.append("")
        lines.append("=== Compiled body state ===")
        lines.append(prompt_block)

    chems = state.get("chemicals") or {}
    if chems:
        lines.append("")
        lines.append("=== Core 10 chemicals (0–10 scale) ===")
        for name in sorted(chems):
            c = chems[name] or {}
            val = c.get("value", 0.0)
            gap = c.get("gap", 0.0)
            label = c.get("label", "")
            gap_s = f"{gap:+.1f}" if isinstance(gap, (int, float)) else str(gap)
            lines.append(f"  {name:<15} {val:>5.2f}/10  gap={gap_s:>5}  [{label}]")

    sec = state.get("second_order") or {}
    third = state.get("third_order") or {}
    if sec:
        lines.append("")
        lines.append("=== Felt metrics (0–100) ===")
        lines.append("  " + ", ".join(f"{k}={v}" for k, v in sec.items()))
    if third:
        lines.append("  " + ", ".join(f"{k}={v}" for k, v in third.items()))

    queue = state.get("secretion_queue") or []
    if queue:
        lines.append("")
        lines.append("=== Active phasic / drives ===")
        for item in queue[:8]:
            rem = item.get("remaining", 0.0)
            rate = item.get("rate_per_sim_hour", 0.0)
            lines.append(f"  {item.get('chemical', '?'):<22} {rem:+.2f}  ({rate:.1f}/hr)")

    return "\n".join(lines)


def _format_mind_summary(ctx: dict[str, Any]) -> str:
    lines: list[str] = []
    body = ctx.get("body_state") or {}
    if body.get("posture"):
        lines.append(f"Body posture: {body['posture']}")
    insula = ctx.get("insula") or {}
    if insula:
        lines.append(
            f"Insula: {insula.get('dominant_affect', '?')} "
            f"(valence={insula.get('valence', '?')}, arousal={insula.get('arousal', '?')}, "
            f"effort={insula.get('effort_budget', 'normal')}, avail={insula.get('availability', '?')})"
        )
        if insula.get("somatic"):
            lines.append(f"Somatic: {insula['somatic']}")
        if insula.get("attention_bias"):
            lines.append(f"Attention: {insula['attention_bias']}")
    pfc = ctx.get("pfc") or {}
    if pfc:
        lines.append(f"PFC: approach={pfc.get('approach', '?')} · tone={pfc.get('tone', '?')}")
        if pfc.get("internal_reaction"):
            lines.append(f"Internal reaction: {pfc['internal_reaction']}")
    degraded = [
        name for name in ("encoder", "insula", "hippocampus", "pfc")
        if isinstance(ctx.get(name), dict) and ctx[name].get("degraded")
    ]
    if degraded:
        lines.append(f"Warning: degraded pillar fallback on {', '.join(degraded)}")
    scene = ctx.get("scene") or {}
    if scene.get("scene_time"):
        lines.append(f"Scene time: {scene['scene_time']}")
    return "\n".join(lines)


def build_server(client: MinaClient | None = None) -> MCPServer:
    """Create and wire the Mina MCPServer instance."""
    api = client or MinaClient()

    mcp = MCPServer(
        name="mina",
        title="Mina Companion & Neurosim",
        description=(
            "Talk directly to Mina and inspect or drive her live Core-10 "
            "neurochemical simulation, live scene, memory traces, and freetime."
        ),
        instructions=(
            "Use `talk_to_mina` to have a conversation with Mina. By default it returns "
            "only what she says so you can interact naturally; pass `include_mind=True` "
            "or call `get_mina_state` / `get_last_turn_trace` when you want to inspect "
            "her chemistry, compiled body state, or internal pillar trace."
        ),
        log_level="WARNING",
    )

    @mcp.tool(
        name="talk_to_mina",
        description=(
            "Send a message to Mina, wait for her full neurosim + pillar pipeline to "
            "complete, and return her reply. Supports `[Host: ...]` stage directions. "
            "Set `include_mind=True` to also see her body posture, felt state, and PFC strategy."
        ),
    )
    async def talk_to_mina(
        message: str,
        username: str = "",
        redo: bool = False,
        include_mind: bool = False,
        timeout_s: float = 180.0,
    ) -> str:
        msg = (message or "").strip()
        if not msg:
            return "Error: message cannot be empty."

        payload: dict[str, Any] = {"message": msg, "redo": bool(redo)}
        if username.strip():
            payload["user"] = username.strip()

        try:
            accepted = await asyncio.to_thread(api.request_json, "POST", "/api/turn", payload)
        except MinaBackendError as e:
            return f"Failed to send message to Mina: {e}"

        turn_id = accepted.get("turn_id")
        deadline = time.monotonic() + max(5.0, float(timeout_s))

        # Poll GET /api/turn until this turn finishes
        turn_error: str | None = None
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            try:
                status = await asyncio.to_thread(api.request_json, "GET", "/api/turn")
            except MinaBackendError as e:
                return f"Lost contact with Mina while waiting for reply: {e}"

            st = status.get("status")
            cur_id = status.get("turn_id")
            if st == "running" and (not turn_id or cur_id == turn_id):
                continue
            if st == "error" and (not turn_id or cur_id == turn_id):
                turn_error = str(status.get("error") or "Unknown pipeline error")
            break
        else:
            return f"Timed out after {timeout_s:.0f}s waiting for Mina to finish turn {turn_id}."

        if turn_error:
            return f"Mina's turn failed: {turn_error}"

        # Pull latest context record for reply + optional mind trace
        ctx: dict[str, Any] = {}
        try:
            ctx = await asyncio.to_thread(api.request_json, "GET", "/api/context")
        except MinaBackendError:
            pass

        reply = str(ctx.get("reply") or "").strip()
        skipped = bool(ctx.get("skipped"))

        # Fallback to chat-store if context wasn't ready
        if not reply and not skipped:
            try:
                store = await asyncio.to_thread(api.request_json, "GET", "/api/chat-store")
                for m in reversed(store.get("messages") or []):
                    if m.get("role") == "assistant" and m.get("content"):
                        reply = str(m["content"]).strip()
                        break
            except MinaBackendError:
                pass

        if skipped:
            out = "(Mina chose silence.)"
        elif reply:
            out = reply
        else:
            out = "(Mina returned an empty reply.)"

        if include_mind and ctx:
            summary = _format_mind_summary(ctx)
            if summary:
                out += f"\n\n---\n{summary}"
        else:
            degraded = [
                name for name in ("encoder", "insula", "hippocampus", "pfc")
                if isinstance(ctx.get(name), dict) and ctx[name].get("degraded")
            ]
            if degraded:
                out += f"\n\n[note: degraded pillar fallback on {', '.join(degraded)}]"

        return out

    @mcp.tool(
        name="get_mina_state",
        description=(
            "Inspect Mina's live Core-10 neurochemistry (0–10 scale), compiled "
            "interoceptive body state, felt metrics, sleep status, and active phasic/drives."
        ),
    )
    async def get_mina_state() -> str:
        try:
            state = await asyncio.to_thread(api.request_json, "GET", "/api/state")
        except MinaBackendError as e:
            return f"Error reading Mina state: {e}"
        return _format_state_report(state)

    @mcp.tool(
        name="get_last_turn_trace",
        description=(
            "Read the full pillar assembly from Mina's most recent turn "
            "(encoder, decoder, compiled body state, insula, memory, hippocampus, PFC, system prompt, reply). "
            "format='markdown' (default) or 'json'."
        ),
    )
    async def get_last_turn_trace(format: str = "markdown") -> str:
        fmt = (format or "markdown").strip().lower()
        try:
            if fmt == "json":
                data = await asyncio.to_thread(api.request_json, "GET", "/api/context")
                return json.dumps(data, indent=2, ensure_ascii=False)
            return await asyncio.to_thread(api.request_text, "/api/context/text")
        except MinaBackendError as e:
            return f"Error reading turn trace: {e}"

    @mcp.tool(
        name="get_live_scene",
        description="Read Mina's current agent-authored live scene (scene_time, clothing, positions, timeline, plans).",
    )
    async def get_live_scene() -> str:
        try:
            data = await asyncio.to_thread(api.request_json, "GET", "/api/scene")
        except MinaBackendError as e:
            return f"Error reading live scene: {e}"
        if not data.get("has_content"):
            return "(No active live scene recorded yet.)"
        return str(data.get("inject") or json.dumps(data.get("scene"), indent=2))

    @mcp.tool(
        name="get_chat_history",
        description="Read recent messages from Mina's server-owned chat transcript.",
    )
    async def get_chat_history(limit: int = 20) -> str:
        try:
            store = await asyncio.to_thread(api.request_json, "GET", "/api/chat-store")
        except MinaBackendError as e:
            return f"Error reading chat history: {e}"
        msgs = list(store.get("messages") or [])
        n = max(1, min(int(limit or 20), 100))
        recent = msgs[-n:]
        if not recent:
            return "(Chat transcript is empty.)"
        lines = []
        for m in recent:
            role = "USER" if m.get("role") == "user" else "MINA"
            lines.append(f"{role}: {m.get('content', '')}")
        return "\n\n".join(lines)

    @mcp.tool(
        name="get_freetime_sessions",
        description="See what Mina has been doing on her own during FREETIME (actions, diary notes, summaries).",
    )
    async def get_freetime_sessions(limit: int = 5) -> str:
        n = max(1, min(int(limit or 5), 30))
        try:
            data = await asyncio.to_thread(api.request_json, "GET", f"/api/freetime?limit={n}")
        except MinaBackendError as e:
            return f"Error reading freetime history: {e}"
        recent = data.get("recent") or []
        if not recent:
            return "(No free-time sessions recorded yet.)"
        lines = []
        for s in recent:
            when = s.get("ts_human") or "?"
            labels = ", ".join(s.get("labels") or []) or "quiet"
            body = (s.get("body") or s.get("summary") or "").strip()
            lines.append(f"[{when}] ({labels})\n{body}")
        return "\n\n---\n\n".join(lines)

    @mcp.tool(
        name="set_mina_chemistry",
        description=(
            "Override one or more Core-10 chemical tonic levels on the 0–10 scale "
            "(dopamine, serotonin, norepinephrine, epinephrine, oxytocin, endorphins, "
            "crh, cortisol, adenosine, melatonin) for testing or experiments."
        ),
    )
    async def set_mina_chemistry(chemicals: dict[str, float]) -> str:
        if not chemicals:
            return "Error: provide at least one chemical name and 0–10 value."
        try:
            res = await asyncio.to_thread(api.request_json, "PATCH", "/api/state", chemicals)
            state = await asyncio.to_thread(api.request_json, "GET", "/api/state")
        except MinaBackendError as e:
            return f"Error updating chemistry: {e}"
        updated = res.get("updated") or []
        posture = (state.get("body_state") or {}).get("posture", "?")
        return f"Updated: {', '.join(updated) or '(none)'} · new posture={posture}"

    @mcp.tool(
        name="advance_mina_time",
        description="Fast-forward Mina's simulation clock by `hours` (walks circadian rhythm, decay, cascades, and sleep).",
    )
    async def advance_mina_time(hours: float) -> str:
        try:
            await asyncio.to_thread(
                api.request_json, "POST", "/api/state/advance", {"hours": float(hours)}, timeout=60.0
            )
            state = await asyncio.to_thread(api.request_json, "GET", "/api/state")
        except MinaBackendError as e:
            return f"Error advancing sim time: {e}"
        return f"Advanced sim by {hours}h.\n\n" + _format_state_report(state)

    @mcp.tool(
        name="trigger_freetime",
        description="Manually trigger one FREETIME cycle (memory consolidation + solitary thought/tool session).",
    )
    async def trigger_freetime() -> str:
        try:
            res = await asyncio.to_thread(
                api.request_json, "POST", "/api/heartbeat", None, timeout=240.0
            )
        except MinaBackendError as e:
            return f"Error triggering freetime: {e}"
        return json.dumps(res, indent=2)

    @mcp.tool(
        name="reset_mina_chemistry",
        description="Reset Mina's Core-10 chemistry back to Big-5 resting baselines (awake; keeps chat and memory).",
    )
    async def reset_mina_chemistry() -> str:
        try:
            res = await asyncio.to_thread(api.request_json, "POST", "/api/state/reset")
        except MinaBackendError as e:
            return f"Error resetting chemistry: {e}"
        return f"Reset to baseline (awake). Chemicals: {json.dumps(res.get('chemicals') or {})}"

    @mcp.resource("mina://state", description="Mina's live Core-10 state and compiled body-state brief")
    async def resource_state() -> str:
        return await get_mina_state()

    @mcp.resource("mina://last-context", description="Markdown dump of Mina's most recent pillar turn trace")
    async def resource_last_context() -> str:
        return await get_last_turn_trace(format="markdown")

    return mcp


def main() -> None:
    server = build_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
