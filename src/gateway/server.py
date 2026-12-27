"""
Mina HTTP backend — chat turn + admin/state API for the Next.js UI (port 5100).

Chat:
  POST /api/turn             — accept a message; pipeline runs server-side (202)
  GET  /api/turn             — turn job status (idle | running | error)
  POST /v1/chat/completions  — OpenAI-compatible; also async-accepted (202 + poll)
  GET  /v1/models

State / admin (proxied by Next):
  GET  /api/state
  PATCH /api/state
  POST /api/state/advance
  GET  /api/events
  GET  /api/history
  GET  /api/freetime         — recent free-time sessions (what she did alone)
  GET  /api/tokens
  GET  /api/stream
  POST /api/heartbeat
  GET  /api/heartbeat/status
  GET  /api/context           — latest pillar assembly (JSON; ?format=md for markdown)
  GET  /api/context/text     — same assembly as markdown
  GET  /api/scene            — live scene snapshot (agent-authored short-term coherence)
  POST /api/conversation/erase — wipe chat logs + window + sliding RAG (keeps chem/KAG)
  GET  /api/substance         — stub
  GET  /api/billing          — stub

Not an Open WebUI / multi-client gateway. Single-user local process.

The turn is fully server-owned: the UI only submits and observes the durable
chat store + SSE. Client disconnect does not cancel the pipeline.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from src.application.infra.log import log
from src.sim.params import CHEMICAL_PARAMS
from src.sim.labels import annotate_chemical

app = FastAPI(title="Mina Gateway", version="2.0")

_sim = None


def set_sim(sim) -> None:
    global _sim
    _sim = sim


# ── helpers ───────────────────────────────────────────────────────────────────

def _chem_value(tonic: float, phasic: float) -> float:
    return tonic + phasic


def _norm_1(tonic: float, phasic: float, norm_max: float) -> float:
    """0-1 fraction of normalization_max."""
    return (tonic + phasic) / norm_max if norm_max else 0.0


def _compute_derived(levels: dict, hour: float | None = None) -> tuple[dict, dict]:
    """Compute second_order (0-100) and third_order (0-100) from Core 10 levels."""
    from src.sim.tick import _circadian_offset, _hour_of_day

    eff_hour = _hour_of_day(time.time()) if hour is None else hour

    def v(chem: str) -> float:
        """Current normalized value, 0-100 scale."""
        lvl = levels.get(chem)
        if not lvl:
            return 50.0
        p = CHEMICAL_PARAMS.get(chem)
        if not p:
            return 50.0
        return max(0.0, min(100.0, _norm_1(lvl["tonic"], lvl["phasic"], p["normalization_max"]) * 100.0))

    def gap(chem: str) -> float:
        """Circadian-adjusted deviation from setpoint, -10 to +10 scale."""
        lvl = levels.get(chem)
        if not lvl:
            return 0.0
        p = CHEMICAL_PARAMS.get(chem)
        if not p:
            return 0.0
        nm = float(p["normalization_max"])
        combined = max(0.0, lvl["tonic"] + lvl["phasic"]) / nm * 10.0
        target = max(0.0, lvl["setpoint"] + _circadian_offset(chem, eff_hour)) / nm * 10.0
        return combined - target

    def clamp(x: float) -> float:
        return round(max(0.0, min(100.0, x)), 1)

    da  = v("dopamine")
    ht  = v("serotonin")
    ne  = v("norepinephrine")
    epi = v("epinephrine")
    oxy = v("oxytocin")
    crt = v("cortisol")
    end = v("endorphins")
    ade = v("adenosine")

    # Gap-centered components so resting floors (OT ~0.8, END ~1.5) read neutral ~50.
    ot_component = clamp(50.0 + gap("oxytocin") * 8.0)
    end_component = clamp(50.0 + gap("endorphins") * 8.0)
    ne_alert = clamp(55.0 + gap("norepinephrine") * 8.0)

    second = {
        "energy":            clamp(ne_alert*0.30 + da*0.30 + (100-ade)*0.25 + (100-crt)*0.15),
        "hedonic_tone":      clamp(ht*0.30 + da*0.25 + end_component*0.25 + ot_component*0.10 + (100-crt)*0.10),
        "arousal":           clamp(ne*0.45 + epi*0.35 + da*0.20),
        "social_warmth":     clamp(ot_component*0.45 + ht*0.20 + end_component*0.20 + (100-crt)*0.15),
        "cognitive_clarity": clamp(ne_alert*0.35 + (100-ade)*0.40 + (100-crt)*0.25),
        "mood_valence":      clamp(ht*0.30 + da*0.20 + ot_component*0.15 + end_component*0.20 + (100-crt)*0.15),
    }

    third = {
        "anxiety":           clamp(18.0 + max(0.0, gap("cortisol"))*6.0 + max(0.0, gap("crh"))*6.0 + max(0.0, gap("norepinephrine"))*3.5),
        "depression":        clamp(15.0 - gap("dopamine")*4.5 - gap("serotonin")*4.5 - min(0.0, gap("endorphins"))*6.0),
        "boredom":           clamp(45.0 - second["arousal"]*0.25 - da*0.30),
        "loneliness":        clamp(20.0 - gap("oxytocin")*5.5 - min(0.0, gap("endorphins"))*7.0),
        "flow":              clamp(second["cognitive_clarity"]*0.45 + second["energy"]*0.30 + da*0.25),
        "physical_distress": clamp(10.0 + max(0.0, gap("cortisol"))*4.5 + max(0.0, ade - 65.0)*0.8),
        "craving":           clamp(15.0 + max(0.0, gap("dopamine"))*5.0 - max(0.0, gap("endorphins"))*3.0),
    }

    return second, third


def _build_secretion_queue(levels: dict, drives: dict[str, float]) -> list[dict]:
    """Live view of active decaying phasic releases and Class 2/3 upstream drives."""
    import math
    from src.sim.params import DRIVE_PARAMS

    entries: list[dict] = []
    for name, lvl in levels.items():
        p = CHEMICAL_PARAMS.get(name)
        if not p:
            continue
        phasic = float(lvl.get("phasic", 0.0))
        if abs(phasic) < 0.05:
            continue
        hl = float(p.get("phasic_half_life_s", 60.0))
        rate_hr = abs(phasic) * (math.log(2.0) / max(1.0, hl)) * 3600.0
        entries.append({
            "chemical": name,
            "remaining": round(phasic, 3),
            "rate_per_sim_hour": round(rate_hr, 2),
        })
    for dname, val in (drives or {}).items():
        v = float(val or 0.0)
        if v < 0.05:
            continue
        spec = DRIVE_PARAMS.get(dname, {})
        hl = float(spec.get("half_life_s", 300.0))
        rate_hr = v * (math.log(2.0) / max(1.0, hl)) * 3600.0
        entries.append({
            "chemical": f"drive:{dname}",
            "remaining": round(v, 3),
            "rate_per_sim_hour": round(rate_hr, 2),
        })
    entries.sort(key=lambda e: abs(e["remaining"]), reverse=True)
    return entries


def _build_state(sim) -> dict:
    from src.sim.tick import _hour_of_day

    levels, sleeping = sim.raw_snapshot()
    drives = sim.drives_snapshot() if hasattr(sim, "drives_snapshot") else {}
    eff_now = sim.current_time() if hasattr(sim, "current_time") else time.time()
    hour = _hour_of_day(eff_now)
    second, third = _compute_derived(levels, hour=hour)
    sleep = sim.sleep_info() if hasattr(sim, "sleep_info") else {
        "sleeping": sleeping,
        "sleep_elapsed_s": 0.0,
        "sleep_started_at": None,
        "last_sleep_started_at": None,
        "last_woke_at": None,
    }

    chemicals = {}
    receptor_sensitivity = {}
    for name, lvl in levels.items():
        p = CHEMICAL_PARAMS.get(name)
        if not p:
            continue
        chemicals[name] = annotate_chemical(
            name,
            tonic=lvl["tonic"],
            phasic=lvl["phasic"],
            setpoint=lvl["setpoint"],
            hour=hour,
        )
        receptor_sensitivity[name] = round(lvl["sensitivity"], 3)

    body_state = sim.body_state() if hasattr(sim, "body_state") else {}

    return {
        "chemicals":          chemicals,
        "drives":             drives,
        "body_state":         body_state,
        "sleeping":           sleeping,
        "sleep_elapsed_s":    sleep.get("sleep_elapsed_s", 0.0),
        "sleep_started_at":   sleep.get("sleep_started_at"),
        "last_sleep_started_at": sleep.get("last_sleep_started_at"),
        "last_woke_at":       sleep.get("last_woke_at"),
        "second_order":       second,
        "third_order":        third,
        "vital_signs":        {},
        "neuroendocrine":     {},
        "immune":             {},
        "pain":               {},
        "neuroplasticity":    {},
        "personality_drift":  {},
        "body":               {},
        "receptor_sensitivity": receptor_sensitivity,
        "cascade_queue":      [],
        "secretion_queue":    _build_secretion_queue(levels, drives),
        "allostatic_load":    0.0,
        "cycle_day":          0,
    }


def _build_history_snapshot(sim) -> dict:
    from src.sim.tick import _hour_of_day

    levels, sleeping = sim.raw_snapshot()
    eff_now = sim.current_time() if hasattr(sim, "current_time") else time.time()
    hour = _hour_of_day(eff_now)
    second, third = _compute_derived(levels, hour=hour)

    chemicals: dict[str, float] = {}
    for name, lvl in levels.items():
        p = CHEMICAL_PARAMS.get(name)
        if not p:
            continue
        combined = max(0.0, lvl["tonic"] + lvl["phasic"])
        chemicals[name] = round(combined / float(p["normalization_max"]) * 10.0, 2)

    return {
        "ts":           time.time(),
        "chemicals":    chemicals,
        "second_order": {k: v / 10.0 for k, v in second.items()},
        "third_order":  {k: v / 10.0 for k, v in third.items()},
        "sleeping":     sleeping,
    }


# ── /v1/models ────────────────────────────────────────────────────────────────

@app.get("/v1/models")
async def list_models():
    return {
        "object": "list",
        "data": [{"id": "mina", "object": "model", "created": 0, "owned_by": "mina"}],
    }


# ── helpers ───────────────────────────────────────────────────────────────────

def _username(body: dict | None = None) -> str:
    from src.config.config import load_config
    body = body or {}
    return (
        load_config().get("username") or body.get("user") or "user"
    ).strip().lower() or "user"


# ── /api/turn — server-owned async chat ───────────────────────────────────────

@app.post("/api/turn")
async def post_turn(request: Request):
    """
    Accept one user message and run the pipeline in the background.

    Returns 202 immediately. The durable transcript (run/ui_chat.json) is
    updated by the server; clients observe via GET /api/chat-store + SSE.
    """
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON."})

    # UI shape: { message, history?, redo, rewind_message }
    # Also accept OpenAI-ish { messages: [...] } for a single trailing user turn.
    user_msg = (body.get("message") or "").strip()
    if not user_msg:
        for m in reversed(body.get("messages") or []):
            if not isinstance(m, dict) or m.get("role") != "user":
                continue
            content = m.get("content", "")
            if isinstance(content, list):
                content = " ".join(
                    part.get("text", "")
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                )
            user_msg = (content or "").strip()
            if user_msg:
                break

    from src.application.infra.plain_text import strip_image_markup

    user_msg = strip_image_markup(user_msg)
    if not user_msg:
        return JSONResponse(status_code=400, content={"error": "Empty message."})

    redo = bool(body.get("redo"))
    rewind_msg = strip_image_markup((body.get("rewind_message") or user_msg or "").strip()) or user_msg
    username = _username(body)

    log(
        "GATEWAY",
        f"Turn accepted: {user_msg[:80]}"
        f"{', redo' if redo else ''}{', edit' if redo and rewind_msg != user_msg else ''}",
    )

    from src.application.infra.turn_job import submit

    status, payload = await submit(
        sim=_sim,
        user_message=user_msg,
        username=username,
        redo=redo,
        rewind_message=rewind_msg,
    )
    return JSONResponse(status_code=status, content=payload)


@app.get("/api/turn")
async def get_turn():
    """Current turn job status for observers (UI)."""
    from src.application.infra.turn_job import get_status
    return get_status()


@app.get("/api/chat-store")
async def get_chat_store():
    """Server-owned chat transcript (read-only view for MCP / clients)."""
    from src.application.infra import ui_chat
    return ui_chat.read_store()


# ── /v1/chat/completions ──────────────────────────────────────────────────────

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    """
    OpenAI-compatible entry. Same server-owned async job as POST /api/turn.

    Returns 202 with { status, turn_id }. Poll GET /api/turn + chat store for
    the reply — the HTTP request no longer blocks for the full pipeline.
    """
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON."})

    messages = body.get("messages", [])
    user_msg = (body.get("message") or "").strip()
    if not user_msg:
        for m in reversed(messages or []):
            if not isinstance(m, dict) or m.get("role") != "user":
                continue
            content = m.get("content", "")
            if isinstance(content, list):
                content = " ".join(
                    part.get("text", "")
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                )
            user_msg = (content or "").strip()
            if user_msg:
                break

    from src.application.infra.plain_text import strip_image_markup

    user_msg = strip_image_markup(user_msg)
    if not user_msg:
        return JSONResponse(status_code=400, content={"error": "No user message found."})

    redo = bool(body.get("redo"))
    rewind_msg = strip_image_markup((body.get("rewind_message") or user_msg or "").strip()) or user_msg
    username = _username(body)

    log(
        "GATEWAY",
        f"Received: {user_msg[:80]}"
        f"{', redo' if redo else ''}{', edit' if redo and rewind_msg != user_msg else ''}",
    )

    from src.application.infra.turn_job import submit

    status, payload = await submit(
        sim=_sim,
        user_message=user_msg,
        username=username,
        redo=redo,
        rewind_message=rewind_msg,
    )
    # Keep a chatcmpl-ish id for tools that expect one.
    if status < 400:
        payload = {
            **payload,
            "id": f"chatcmpl-{payload.get('turn_id') or uuid.uuid4().hex[:12]}",
            "object": "chat.completion.accepted",
            "created": int(time.time()),
            "model": "mina",
        }
    return JSONResponse(status_code=status, content=payload)


# ── /health ───────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok"}


# ── /api/state ────────────────────────────────────────────────────────────────

@app.get("/api/state")
async def get_state():
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})
    return _build_state(_sim)


@app.patch("/api/state")
async def patch_state(request: Request):
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON."})

    updated = []
    for chemical, value in body.items():
        if _sim.set_chemical(chemical, float(value)):
            updated.append(chemical)
    return {"ok": True, "updated": updated}


@app.post("/api/state/advance")
async def advance_state(request: Request):
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})
    try:
        body = await request.json()
        hours = float(body.get("hours", 1.0))
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON."})

    _sim.advance(hours)
    return {"ok": True, "advanced_hours": hours}


@app.post("/api/state/reset")
async def reset_state():
    """Reset chemistry to Big-5 baselines, clear prior emotional carryover, and wake if sleeping."""
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})
    norms = _sim.reset_to_baseline()
    # Also drop prior_emotional_state so Insula doesn't carry over old mood after a chemistry reset.
    from pathlib import Path
    from src.config.config import RUN_DIR
    prior_emotion = Path(RUN_DIR) / "prior_emotional_state.json"
    try:
        if prior_emotion.exists():
            prior_emotion.unlink()
    except OSError:
        pass
    log("GATEWAY", "State reset to baseline (prior emotional state cleared).")
    return {"ok": True, "sleeping": False, "chemicals": norms}


@app.post("/api/factory-reset")
async def factory_reset():
    """
    Full reset: wipe all conversation history, scene, diary, RAG, relationship
    memory, and free-time sessions, AND reset Core 10 chemistry, drives,
    receptors, and sleep back to clean Big-5 baselines.

    Keeps identity/MINA.md and config.json.
    """
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})
    from src.application.infra.turn_job import is_running
    if is_running():
        return JSONResponse(
            status_code=409,
            content={"error": "Cannot factory reset while a turn is running."},
        )
    from src.brain.pipeline import erase_chat_history
    from src.application.infra.stream_bus import stream_bus
    erased = erase_chat_history()
    norms = _sim.reset_to_baseline()
    stream_bus.emit("scene_update", {})
    log("GATEWAY", f"Full factory reset complete: erased={erased.get('removed')}")
    return {
        "ok": True,
        "sleeping": False,
        "chemicals": norms,
        "removed": erased.get("removed", []),
    }


@app.post("/api/conversation/erase")
async def erase_conversation():
    """
    Erase everything historical: transcript, scene, diary, RAG, relationship
    notes, free-time sessions, and the logs those were read from.

    Leaves current chemistry, identity/MINA.md, and config.json.
    """
    from src.application.infra.turn_job import is_running
    if is_running():
        return JSONResponse(
            status_code=409,
            content={"error": "Cannot erase while a turn is running."},
        )
    from src.brain.pipeline import erase_chat_history
    from src.application.infra.stream_bus import stream_bus
    result = erase_chat_history()
    stream_bus.emit("scene_update", {})
    log("GATEWAY", f"Conversation erased: {result.get('removed')}")
    return result


# ── /api/events ───────────────────────────────────────────────────────────────

@app.get("/api/events")
async def get_events(limit: int = 150):
    from src.application.infra.events import read_events
    return read_events(limit=limit)


# ── /api/freetime ─────────────────────────────────────────────────────────────

@app.get("/api/freetime")
async def get_freetime(limit: int = 40, ts: float | None = None):
    """
    Recent free-time sessions.

    Query:
      limit — how many compact sessions in `recent`
      ts    — if set, also return full `detail` (tools + pillar context)
    """
    from src.freetime.freetime import read_freetime_history
    return read_freetime_history(limit=limit, detail_ts=ts)


@app.get("/api/freetime/text")
async def get_freetime_text(ts: float | None = None):
    """Markdown dump of a free-time session (default: latest with full detail)."""
    from src.freetime.freetime import (
        read_freetime_history,
        format_freetime_markdown,
        write_last_freetime_markdown,
    )
    data = read_freetime_history(limit=5, detail_ts=ts)
    session = data.get("detail")
    if session is None and data.get("last") and data["last"].get("ts") is not None:
        data = read_freetime_history(limit=5, detail_ts=float(data["last"]["ts"]))
        session = data.get("detail")
    if not session:
        return Response(content="(no free-time sessions yet)\n", media_type="text/markdown")
    md = format_freetime_markdown(session)
    if ts is None:
        write_last_freetime_markdown(session)
    return Response(content=md, media_type="text/markdown; charset=utf-8")


# ── /api/history ──────────────────────────────────────────────────────────────

@app.get("/api/history")
async def get_history(hours: float = 6, limit: int = 2000):
    from src.application.infra.history import read
    return read(hours=hours, limit=limit)


# ── /api/tokens ───────────────────────────────────────────────────────────────

@app.get("/api/tokens")
async def get_tokens():
    from src.application.infra import token_stats
    return token_stats.get()


# ── /api/stream ───────────────────────────────────────────────────────────────

@app.get("/api/stream")
async def stream_state():
    """
    SSE: state snapshots + live pipeline events (stream.jsonl) + tick obs.

    Pillar events (emotion_pillar, context_pillar, reasoning, …) arrive as the
    turn runs so the UI can reveal thinking before the reply returns.
    """
    from pathlib import Path
    from src.config.config import RUN_DIR
    obs_file = Path(RUN_DIR) / "obs.jsonl"
    stream_file = Path(RUN_DIR) / "stream.jsonl"

    async def generator():
        # Send an initial state snapshot so the client has data immediately
        if _sim is not None:
            try:
                snap = _build_history_snapshot(_sim)
                payload = {
                    "chemicals":    snap["chemicals"],
                    "second_order": {k: v * 10 for k, v in snap["second_order"].items()},
                    "third_order":  {k: v * 10 for k, v in snap["third_order"].items()},
                    "sleeping":     snap["sleeping"],
                }
                yield f"data: {json.dumps({'type': 'state_snapshot', 'payload': payload})}\n\n"
            except Exception:
                pass

        # Tail from end — only live events (not historical backlog)
        obs_offset = obs_file.stat().st_size if obs_file.exists() else 0
        stream_offset = stream_file.stat().st_size if stream_file.exists() else 0
        last_snap_ts = 0.0

        while True:
            await asyncio.sleep(0.35)
            try:
                # Live pipeline / pillar events (fast poll)
                if stream_file.exists():
                    size = stream_file.stat().st_size
                    if size < stream_offset:
                        stream_offset = 0  # rotated / truncated
                    if size > stream_offset:
                        with open(stream_file) as f:
                            f.seek(stream_offset)
                            new_data = f.read()
                            stream_offset = f.tell()
                        for line in new_data.splitlines():
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                evt = json.loads(line)
                                # stream.jsonl lines already have type + payload
                                yield f"data: {json.dumps(evt)}\n\n"
                            except Exception:
                                pass

                # Tick observations
                if obs_file.exists():
                    size = obs_file.stat().st_size
                    if size < obs_offset:
                        obs_offset = 0
                    if size > obs_offset:
                        with open(obs_file) as f:
                            f.seek(obs_offset)
                            new_data = f.read()
                            obs_offset = f.tell()
                        for line in new_data.splitlines():
                            line = line.strip()
                            if line:
                                try:
                                    obs = json.loads(line)
                                    yield f"data: {json.dumps({'type': 'tick_obs', 'payload': obs})}\n\n"
                                except Exception:
                                    pass

                # Periodic full state snapshot
                now = time.time()
                if _sim is not None and now - last_snap_ts >= 8:
                    snap = _build_history_snapshot(_sim)
                    payload = {
                        "chemicals":    snap["chemicals"],
                        "second_order": {k: v * 10 for k, v in snap["second_order"].items()},
                        "third_order":  {k: v * 10 for k, v in snap["third_order"].items()},
                        "sleeping":     snap["sleeping"],
                    }
                    yield f"data: {json.dumps({'type': 'state_snapshot', 'payload': payload})}\n\n"
                    last_snap_ts = now
            except Exception:
                pass

    return StreamingResponse(generator(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


# ── /api/obs ──────────────────────────────────────────────────────────────────

@app.get("/api/obs")
async def get_obs(limit: int = 200, hours: float | None = None):
    from src.sim.observer import read_obs
    return read_obs(limit=limit, hours=hours)


# ── /api/heartbeat ────────────────────────────────────────────────────────────

_heartbeat_state: dict = {"last_run": None, "running": False}


@app.post("/api/heartbeat")
async def run_heartbeat():
    if _sim is None:
        return JSONResponse(status_code=503, content={"error": "Sim not initialized."})
    if _heartbeat_state["running"]:
        return {"ok": False, "message": "Already running"}
    _heartbeat_state["running"] = True
    try:
        from src.freetime.freetime import run_freetime
        await run_freetime(_sim)
        _heartbeat_state["last_run"] = time.time()
        return {"ok": True, "message": "Freetime run complete"}
    except Exception as e:
        return {"ok": False, "message": str(e)}
    finally:
        _heartbeat_state["running"] = False


@app.get("/api/heartbeat/status")
async def heartbeat_status():
    return {
        "last_run":   _heartbeat_state["last_run"],
        "is_running": _heartbeat_state["running"],
    }


# ── /api/substance ────────────────────────────────────────────────────────────

@app.get("/api/substance")
async def get_substances():
    return {}


# ── /api/billing ─────────────────────────────────────────────────────────────

@app.get("/api/billing")
async def get_billing():
    return {"cap": 0.0, "used": 0.0, "remaining": 0.0, "period": "n/a"}


# ── /api/context ──────────────────────────────────────────────────────────────

@app.get("/api/context")
async def get_context(request: Request):
    """
    Most recent pillar context assembly.

    Default: JSON (structured for UI).
    ?format=md|text  or Accept: text/markdown|text/plain → readable markdown.
    Durable files: run/last_context.json and run/last_context.md (agent-friendly).
    """
    from src.brain.context_log import read_last_context, read_last_context_markdown

    fmt = (request.query_params.get("format") or "").strip().lower()
    accept = (request.headers.get("accept") or "").lower()
    want_text = fmt in ("md", "markdown", "text", "plain") or (
        ("text/markdown" in accept or "text/plain" in accept)
        and "application/json" not in accept
    )

    if want_text:
        body = read_last_context_markdown()
        return Response(
            content=body,
            media_type="text/markdown; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    record = read_last_context()
    if record is None:
        return JSONResponse(
            status_code=404,
            content={"error": "No context assembly yet. Send a chat message first."},
        )
    return record


@app.get("/api/context/text")
async def get_context_text():
    """Plain markdown of the latest assembly (agent-friendly)."""
    from src.brain.context_log import read_last_context_markdown
    body = read_last_context_markdown()
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/scene")
async def get_scene():
    """
    Live scene snapshot: clothing, positions, scene_time, timeline, plans.
    Agent-authored each reply; host stores and re-injects next turn.
    """
    from src.brain.scene_context import (
        format_scene_block,
        load_scene,
        scene_has_content,
    )
    from src.brain.context_log import read_last_context

    sc = load_scene()
    has = scene_has_content(sc)
    last = read_last_context() or {}
    return {
        "scene": sc if has else {
            "clothing": [],
            "positions": [],
            "scene_time": "",
            "timeline": [],
            "plans": [],
            "updated_at": 0,
        },
        "has_content": has,
        "inject": format_scene_block(sc, for_agent=True) if has else "",
        "system_prompt": last.get("system_prompt") or "",
        "updated_at": sc.get("updated_at") if has else 0,
    }


@app.delete("/api/scene/timeline")
async def delete_scene_timeline():
    """Clear timeline[] from the live scene while preserving setting/clothing/positions."""
    from src.brain.scene_context import load_scene, save_scene, clear_scene, scene_has_content
    from src.application.infra.stream_bus import stream_bus

    sc = load_scene()
    sc["timeline"] = []
    sc["updated_at"] = time.time()
    if scene_has_content(sc):
        save_scene(sc)
        stream_bus.emit("scene_update", sc)
    else:
        clear_scene()
        sc = {
            "clothing": [],
            "positions": [],
            "scene_time": "",
            "timeline": [],
            "plans": [],
            "updated_at": 0,
        }
        stream_bus.emit("scene_update", {})
    log("GATEWAY", "Scene timeline cleared.")
    return {"ok": True, "scene": sc}


@app.delete("/api/scene")
async def delete_scene():
    """Clear the entire live scene (setting, clothing, positions, timeline, plans)."""
    from src.brain.scene_context import clear_scene
    from src.application.infra.stream_bus import stream_bus

    clear_scene()
    stream_bus.emit("scene_update", {})
    log("GATEWAY", "Live scene cleared.")
    return {"ok": True}


# ── /api/memory ───────────────────────────────────────────────────────────────

@app.get("/api/memory")
async def get_memory():
    """Inspect every memory store Mina reads: short-term window, RAG, KAG, relationships, scene, logs."""
    from src.hippocampus.hippocampus import inspect_memories
    from src.brain.scene_context import load_scene, scene_has_content

    data = await asyncio.to_thread(inspect_memories, _username())
    sc = load_scene()
    data["scene"] = {
        "has_content": scene_has_content(sc),
        "scene_time": sc.get("scene_time") or "",
        "timeline_count": len(sc.get("timeline") or []),
        "plans_count": len(sc.get("plans") or []),
    }
    return data


@app.delete("/api/memory/{scope}")
async def delete_memory(scope: str):
    """
    Selectively wipe one memory store (or 'all' for every non-chemistry store).
    Valid scopes: window, rag, kag, relationships, logs, all.
    """
    from pathlib import Path
    from src.config.config import RUN_DIR
    from src.application.infra.turn_job import is_running
    from src.application.infra import ui_chat
    from src.application.infra.stream_bus import stream_bus
    from src.hippocampus.hippocampus import (
        rag_wipe,
        sliding_rag_wipe,
        wipe_kag,
        wipe_relationships,
    )

    if is_running():
        return JSONResponse(
            status_code=409,
            content={"error": "Cannot wipe memory while a turn is running."},
        )

    scope = scope.strip().lower()
    run = Path(RUN_DIR)
    removed: list[str] = []

    if scope == "window":
        for fname in ("decoder_window.json", "prior_emotional_state.json"):
            p = run / fname
            if p.exists():
                p.unlink(missing_ok=True)
                removed.append(fname)
        await asyncio.to_thread(sliding_rag_wipe)
        removed.append("sliding_rag")
        ui_chat.clear_messages()
        removed.append("ui_chat")
    elif scope == "rag":
        await asyncio.to_thread(rag_wipe)
        removed.append("rag")
    elif scope == "kag":
        removed.extend(await asyncio.to_thread(wipe_kag))
    elif scope == "relationships":
        removed.extend(await asyncio.to_thread(wipe_relationships))
    elif scope == "logs":
        for p in run.glob("conversation-*.jsonl"):
            p.unlink(missing_ok=True)
            removed.append(p.name)
        for fname in ("consolidation_state.json", "turns.jsonl", "freetime_log.jsonl", "last_freetime.json", "last_freetime.md"):
            p = run / fname
            if p.exists():
                p.unlink(missing_ok=True)
                removed.append(fname)
    elif scope == "all":
        from src.brain.pipeline import erase_chat_history
        res = await asyncio.to_thread(erase_chat_history)
        removed.extend(res.get("removed") or [])
        stream_bus.emit("scene_update", {})
    else:
        return JSONResponse(
            status_code=400,
            content={"error": f"Unknown memory scope: {scope!r}. Expected window, rag, kag, relationships, logs, or all."},
        )

    log("GATEWAY", f"Memory wiped ({scope}): {removed}")
    return {"ok": True, "scope": scope, "removed": removed}
