"""
Pipeline — per-turn orchestration and shared pillar runner.

Per turn (5 LLM calls total):
  1. Encoder (amygdala)     — state-blind salience appraisal
  2. Chemistry function     — Class 1 deltas + Class 2/3 upstream drives
  3. Interoceptive compiler — deterministic BodyState brief (zero raw-unit traps)
  4. Insula pillar          — context-aware felt state (body weather + incoming message)
  5. Memory retrieval       — parallel KAG + RAG (sliding + episodic), deterministic formatting
  6. Hippocampus pillar     — situational summary framed by felt state + live scene
  7. PFC pillar             — backend regulation + response strategy + system prompt
  8. Mouth (Mina)           — text reply + re-authored live scene JSON
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

from src.application.infra import token_stats
from src.application.infra.client import chat_create
from src.application.infra.log import log
from src.application.infra.plain_text import strip_image_markup
from src.application.infra.stream_bus import stream_bus
from src.config.config import MODEL, get_conversation_file, RUN_DIR
from src.sim.sim import Sim

from .encoder import encode, neutral_appraisal
from .insula import run_insula
from .hippocampus_pillar import run_hippocampus
from .pfc import run_pfc, build_system_prompt
from .context_assembly import (
    assemble_window_context,
    assemble_rag_context,
    format_recent_excerpt,
)
from .context_log import build_record, write_last_context
from .scene_context import (
    apply_scene_from_mouth,
    clear_scene,
    format_scene_block,
    load_scene,
    mouth_scene_instructions,
    save_scene,
    scene_fields_from_mouth,
    scene_has_content,
)
from .time_context import format_host_time_block
from .stage_direction import (
    apply_direction_to_strategy,
    format_mouth_block,
    parse_stage_direction,
    visible_speech,
)


def _emit_stage(stage: str, label: str) -> None:
    stream_bus.emit("stage", {"stage": stage, "label": label})


def _memory_excerpts(text: str, bucket: str, limit: int = 3) -> None:
    if not text or not text.strip():
        return
    chunks = [c.strip() for c in text.split("\n\n") if c.strip()]
    for i, chunk in enumerate(chunks[:limit]):
        excerpt = chunk[:220] + ("…" if len(chunk) > 220 else "")
        stream_bus.emit("rag_hit", {"index": i, "excerpt": excerpt, "bucket": bucket})


_DECODER_WINDOW_MAX = 20
_MINA_WINDOW = 8


def _atomic_write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{time.time_ns()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp, path)


def _load_decoder_window() -> list[dict]:
    path = os.path.join(RUN_DIR, "decoder_window.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save_decoder_window(window: list[dict]) -> None:
    _atomic_write_json(os.path.join(RUN_DIR, "decoder_window.json"), window)


def _append_conversation(role: str, content) -> None:
    path = get_conversation_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"role": role, "content": content, "ts": time.time()}) + "\n")


def rewind_for_redo(user_message: str) -> dict:
    """Drop the trailing turn so redo can re-run without duplicating the user message."""
    target = (user_message or "").strip()
    popped_window: list[str] = []
    window = _load_decoder_window()
    if window and window[-1].get("role") == "assistant":
        window.pop()
        popped_window.append("assistant")
    if (
        window
        and window[-1].get("role") == "user"
        and (window[-1].get("content") or "").strip() == target
    ):
        window.pop()
        popped_window.append("user")
    if popped_window:
        _save_decoder_window(window)

    popped_log: list[str] = []
    path = get_conversation_file()
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        lines = []
    rows: list[dict] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if rows and rows[-1].get("role") == "assistant":
        rows.pop()
        popped_log.append("assistant")
    if (
        rows
        and rows[-1].get("role") == "user"
        and (rows[-1].get("content") or "").strip() == target
    ):
        rows.pop()
        popped_log.append("user")
    if popped_log:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{time.time_ns()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(tmp, path)

    result = {"window": popped_window, "conversation": popped_log}
    if popped_window or popped_log:
        log("PIPELINE", f"redo rewind: window={popped_window} conversation={popped_log}")
    return result


def _load_prior_emotional_state() -> dict | None:
    path = os.path.join(RUN_DIR, "prior_emotional_state.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _save_prior_emotional_state(state: dict) -> None:
    _atomic_write_json(os.path.join(RUN_DIR, "prior_emotional_state.json"), state)


async def run_pillar_chain(
    *,
    stimulus: str,
    retrieval_query: str,
    decoder_window: list[dict],
    prior_history: list[dict],
    sim: Sim,
    relationship_modifier: float,
    turn_depth: int,
    directions: list[str] | None = None,
    skip_encoder: bool = False,
    emit_stream: bool = True,
) -> dict[str, Any]:
    """
    Shared pillar execution chain used by both chat turns and FREETIME.

    Keeps both paths in lockstep: encoder → chemistry → interoceptive compiler
    → context-aware insula → parallel memory retrieval → hippocampus → PFC.
    """
    from src.hippocampus.hippocampus import (
        build_kag_context,
        sliding_rag_query,
        build_rag_context_dual,
    )

    dirs = list(directions or [])

    # 1. Encoder (state-blind)
    if skip_encoder:
        encoder_output = neutral_appraisal()
        log("PIPELINE", "stage direction only — encoder skipped; mood unchanged by the note")
    else:
        encoder_output = await asyncio.to_thread(encode, stimulus, prior_history)

    axes = {
        k: v for k, v in encoder_output.items() if not isinstance(v, (dict, list))
    }

    # 2. Chemistry function (Class 1 deltas + Class 2/3 upstream drives)
    chem_deltas = await asyncio.to_thread(
        sim.apply_chemistry_from_encoder,
        encoder_output,
        relationship_modifier,
        turn_depth,
    )
    if emit_stream:
        _emit_stage("chemistry", "Chemistry settling")
        encoder_preview = (
            "(stage direction only — mood unchanged)"
            if skip_encoder
            else (stimulus or retrieval_query)[:120]
        )
        stream_bus.emit("encoder", {
            "preview": encoder_preview,
            "axes": axes,
            "deltas": chem_deltas or {},
            "relationship_modifier": relationship_modifier,
            "degraded": bool(encoder_output.get("degraded")),
        })

    # 3. Deterministic snapshots (pure decoder + compiled interoceptive brief)
    decoded = await asyncio.to_thread(sim.snapshot)
    body_state = await asyncio.to_thread(sim.body_state)
    big5 = sim.get_big5()
    if emit_stream and isinstance(body_state, dict):
        stream_bus.emit("body_state", {
            "posture": body_state.get("posture", "baseline"),
            "max_intensity": body_state.get("max_intensity", 0),
            "sleeping": bool(body_state.get("sleeping", False)),
            "axes": body_state.get("axes") or {},
            "momentum": body_state.get("momentum") or [],
            "behavioral_biases": body_state.get("behavioral_biases") or [],
            "prompt_block": body_state.get("prompt_block", ""),
        })

    # 4. Context-aware Insula pillar (fuses compiled body weather + what just landed)
    if emit_stream:
        _emit_stage("feel", "Feeling")
    prior_emotional = _load_prior_emotional_state()
    recent_excerpt = format_recent_excerpt(prior_history, limit=4)
    insula_stimulus = (
        stimulus
        if stimulus
        else (" / ".join(dirs) if dirs else retrieval_query)
    )
    insula_output = await asyncio.to_thread(
        run_insula,
        decoded,
        big5,
        prior_emotional,
        body_state=body_state,
        stimulus=insula_stimulus,
        recent_excerpt=recent_excerpt,
    )
    if emit_stream:
        stream_bus.emit("emotion_pillar", {
            "dominant_affect": insula_output.get("dominant_affect", ""),
            "trend": insula_output.get("trend", ""),
            "arousal": insula_output.get("arousal", 50),
            "valence": insula_output.get("valence", 50),
            "availability": insula_output.get("availability", ""),
            "dominant_drive": insula_output.get("dominant_drive", ""),
            "emotional_response_texturing": insula_output.get("emotional_response_texturing", ""),
            "emotional_summary": insula_output.get("emotional_summary", ""),
            "somatic": insula_output.get("somatic", ""),
            "attention_bias": insula_output.get("attention_bias", ""),
            "effort_budget": insula_output.get("effort_budget", "normal"),
            "degraded": bool(insula_output.get("degraded")),
        })

    # 5. Memory retrieval (parallel KAG without duplicate MINA.md + sliding + episodic)
    if emit_stream:
        _emit_stage("remember", "Remembering")
    kag_context, sliding_result, (semi_recent, historical) = await asyncio.gather(
        asyncio.to_thread(build_kag_context, retrieval_query, include_identity=False),
        asyncio.to_thread(sliding_rag_query, retrieval_query),
        asyncio.to_thread(build_rag_context_dual, retrieval_query),
    )
    experiences_result = "\n".join(filter(None, [semi_recent, historical]))
    if emit_stream:
        _memory_excerpts(sliding_result or "", "sliding")
        _memory_excerpts(experiences_result or "", "episodic")
        if kag_context:
            for line in (kag_context or "").split("\n")[:3]:
                line = line.strip()
                if line:
                    stream_bus.emit("kag_selection", {
                        "filename": line[:80],
                        "excerpt": line[:200],
                    })

    # 6. Deterministic context formatting + live scene (zero extra LLM hops!)
    prior_scene = load_scene()
    scene_block = (
        format_scene_block(prior_scene, for_agent=True)
        if scene_has_content(prior_scene)
        else ""
    )
    window_context = assemble_window_context(decoder_window)
    rag_context = assemble_rag_context(sliding_result or "", experiences_result)

    # 7. Hippocampus pillar
    if emit_stream:
        _emit_stage("situate", "Situating")
    context_output = await asyncio.to_thread(
        run_hippocampus,
        insula_output,
        window_context,
        rag_context,
        scene_block,
        stage_directions=dirs or None,
    )
    if emit_stream:
        stream_bus.emit("context_pillar", {
            "social_context": context_output.get("social_context", ""),
            "urgency": context_output.get("urgency", "none"),
            "notable": context_output.get("notable"),
            "situational_summary": context_output.get("situational_summary", ""),
            "degraded": bool(context_output.get("degraded")),
        })

    # 8. PFC pillar
    if emit_stream:
        _emit_stage("decide", "Deciding")
    pfc_message = (
        stimulus
        if stimulus
        else "(No new spoken line. The stage direction is the beat.)"
    )
    pfc_output = await asyncio.to_thread(
        run_pfc,
        insula_output,
        context_output,
        pfc_message,
        big5,
        scene_block,
        stage_directions=dirs or None,
    )
    if dirs:
        pfc_output = apply_direction_to_strategy(pfc_output, dirs)
    if emit_stream:
        stream_bus.emit("reasoning", {
            "approach": pfc_output.get("approach", ""),
            "tone": pfc_output.get("tone", ""),
            "internal_reaction": pfc_output.get("internal_reaction", ""),
            "lead_with": pfc_output.get("lead_with", ""),
            "strategy_rationale": pfc_output.get("strategy_rationale", ""),
            "degraded": bool(pfc_output.get("degraded")),
        })

    return {
        "encoder_output": encoder_output,
        "chem_deltas": chem_deltas,
        "decoded": decoded,
        "body_state": body_state,
        "big5": big5,
        "insula_output": insula_output,
        "kag_context": kag_context or "",
        "sliding_result": sliding_result or "",
        "experiences_result": experiences_result,
        "window_context": window_context,
        "rag_context": rag_context,
        "prior_scene": prior_scene,
        "scene_block": scene_block,
        "context_output": context_output,
        "pfc_output": pfc_output,
    }


async def run_turn(
    message: str,
    username: str,
    sim: Sim,
) -> dict:
    """Run the full per-turn pipeline. Returns {"reply": str}."""
    ts = time.time()
    message = strip_image_markup(message)
    if not message:
        log("USER", f"{username}: (dropped image-only message)")
        return {"reply": ""}
    log("USER", f"{username}: {message[:120]}")

    parsed = parse_stage_direction(message)
    directions = list(parsed.directions)
    stimulus = parsed.speech if parsed.matched else message
    if directions:
        log("PIPELINE", f"stage direction ({len(directions)}): {directions[0][:80]}")

    stream_bus.new_trace()
    stream_bus.emit("stimulus_land", {"preview": message[:280]})
    _emit_stage("sense", "Sensing")

    decoder_window = _load_decoder_window()
    prior_history = list(decoder_window)

    decoder_window.append({"role": "user", "content": message, "ts": ts})
    _append_conversation("user", message)

    from src.hippocampus.hippocampus import get_relationship_modifier
    relationship_modifier = await asyncio.to_thread(get_relationship_modifier, username)
    log("PIPELINE", f"relationship_modifier({username})={relationship_modifier}")

    # Sliding RAG write (post-user-message) in background
    asyncio.create_task(_sliding_rag_write_async(list(decoder_window)))

    if parsed.matched:
        retrieval_query = "\n".join(p for p in (stimulus, *directions) if p)
    else:
        retrieval_query = message

    pillars = await run_pillar_chain(
        stimulus=stimulus,
        retrieval_query=retrieval_query,
        decoder_window=decoder_window,
        prior_history=prior_history,
        sim=sim,
        relationship_modifier=relationship_modifier,
        turn_depth=len(decoder_window),
        directions=directions,
        skip_encoder=bool(parsed.matched and not stimulus),
        emit_stream=True,
    )

    encoder_output = pillars["encoder_output"]
    decoded = pillars["decoded"]
    body_state = pillars["body_state"]
    big5 = pillars["big5"]
    insula_output = pillars["insula_output"]
    kag_context = pillars["kag_context"]
    sliding_result = pillars["sliding_result"]
    experiences_result = pillars["experiences_result"]
    window_context = pillars["window_context"]
    rag_context = pillars["rag_context"]
    prior_scene = pillars["prior_scene"]
    scene_block = pillars["scene_block"]
    context_output = pillars["context_output"]
    pfc_output = pillars["pfc_output"]

    if pfc_output.get("skip_primary_response"):
        log("PIPELINE", "PFC chose silence.")
        stream_bus.emit("response_complete", {
            "text": "",
            "token_count": 0,
            "skipped": True,
        })
        _save_prior_emotional_state(insula_output)
        _trim_and_save_window(decoder_window)
        _persist_context(
            ts=ts,
            username=username,
            message=message,
            encoder_output=encoder_output,
            relationship_modifier=relationship_modifier,
            decoder_snapshot=decoded,
            body_state=body_state,
            big5=big5,
            window_context=window_context,
            rag_context=rag_context,
            kag_context=kag_context,
            sliding_result=sliding_result,
            experiences_result=experiences_result,
            insula_output=insula_output,
            context_output=context_output,
            pfc_output=pfc_output,
            system_prompt="",
            reply="",
            skipped=True,
            scene=prior_scene if scene_has_content(prior_scene) else None,
        )
        token_stats.increment_turns()
        return {"reply": ""}

    # Build system prompt (MINA.md included once here; kag_context omits it)
    system_prompt = build_system_prompt(
        insula_output, context_output, pfc_output, scene_block=scene_block
    )
    if kag_context:
        system_prompt += f"\n\n[Memory]\n{kag_context}"

    last_activity_ts = None
    for m in reversed(prior_history):
        t = m.get("ts")
        if isinstance(t, (int, float)) and t > 0:
            last_activity_ts = float(t)
            break
    system_prompt += "\n\n" + format_host_time_block(last_activity_ts=last_activity_ts)
    system_prompt += (
        "\n\nYou have no camera and cannot send images. "
        "Reply in text only. Do not write image markdown, image URLs, or photo captions."
    )
    system_prompt += "\n\n" + mouth_scene_instructions()
    if directions:
        system_prompt += "\n\n" + format_mouth_block(directions)

    # Mouth LLM call
    _emit_stage("speak", "Speaking")
    mina_window = decoder_window[-_MINA_WINDOW:]
    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    for m in mina_window:
        if m.get("role") not in ("user", "assistant") or not m.get("content"):
            continue
        content = m["content"]
        if m["role"] == "user":
            content = visible_speech(content)
            if not content:
                continue
        content = strip_image_markup(content)
        if not content:
            continue
        messages.append({"role": m["role"], "content": content})

    reply = ""
    final_mouth: dict | None = None

    resp = await asyncio.to_thread(
        chat_create,
        model=MODEL,
        messages=messages,
        max_tokens=1024,
        mouth=True,
        call_label="mouth",
    )
    msg = resp.choices[0].message
    reply = strip_image_markup(msg.content or "")
    mouth_obj = getattr(msg, "mouth", None)
    if isinstance(mouth_obj, dict):
        final_mouth = mouth_obj

    # Persist agent-authored live scene
    next_scene = prior_scene
    if isinstance(final_mouth, dict):
        fields = scene_fields_from_mouth(final_mouth)
        if fields:
            applied = apply_scene_from_mouth(prior_scene, fields)
            if applied is not None:
                save_scene(applied)
                next_scene = applied
                log(
                    "SCENE",
                    f"time={applied.get('scene_time', '')[:60]!r} "
                    f"clothing={len(applied.get('clothing') or [])} "
                    f"timeline={len(applied.get('timeline') or [])} "
                    f"plans={len(applied.get('plans') or [])}",
                )
            else:
                clear_scene()
                next_scene = {}
        stream_bus.emit("scene_update", {
            "scene_time": (next_scene or {}).get("scene_time", ""),
            "clothing": (next_scene or {}).get("clothing") or [],
            "positions": (next_scene or {}).get("positions") or [],
            "timeline": (next_scene or {}).get("timeline") or [],
            "plans": (next_scene or {}).get("plans") or [],
        })

    log("MINA", (reply[:120] if reply else "(empty)"))

    stream_bus.emit("response_complete", {
        "text": reply or "",
        "token_count": 0,
        "skipped": False,
    })

    # Post-turn bookkeeping
    decoder_window.append({"role": "assistant", "content": reply, "ts": time.time()})
    _append_conversation("assistant", reply)
    asyncio.create_task(_sliding_rag_write_async(list(decoder_window)))

    _save_prior_emotional_state(insula_output)
    _trim_and_save_window(decoder_window)

    _persist_context(
        ts=ts,
        username=username,
        message=message,
        encoder_output=encoder_output,
        relationship_modifier=relationship_modifier,
        decoder_snapshot=decoded,
        body_state=body_state,
        big5=big5,
        window_context=window_context,
        rag_context=rag_context,
        kag_context=kag_context,
        sliding_result=sliding_result,
        experiences_result=experiences_result,
        insula_output=insula_output,
        context_output=context_output,
        pfc_output=pfc_output,
        system_prompt=system_prompt,
        reply=reply,
        skipped=False,
        scene=next_scene if scene_has_content(next_scene) else None,
    )
    token_stats.increment_turns()

    return {"reply": reply}


def _persist_context(
    *,
    ts: float,
    username: str,
    message: str,
    encoder_output: dict,
    relationship_modifier: float,
    decoder_snapshot: dict,
    body_state: dict | None = None,
    big5: dict,
    window_context: str,
    rag_context: str,
    kag_context: str,
    sliding_result: str,
    experiences_result: str,
    insula_output: dict,
    context_output: dict,
    pfc_output: dict,
    system_prompt: str,
    reply: str,
    skipped: bool,
    source: str = "chat",
    scene: dict | None = None,
) -> None:
    """Write turns.jsonl append + run/last_context.{json,md}."""
    record = build_record(
        ts=ts,
        username=username,
        message=message,
        source=source,
        encoder_output=encoder_output,
        relationship_modifier=relationship_modifier,
        decoder_snapshot=decoder_snapshot,
        body_state=body_state,
        big5=big5,
        window_context=window_context,
        rag_context=rag_context,
        kag_context=kag_context,
        sliding_result=sliding_result,
        experiences_result=experiences_result,
        insula_output=insula_output,
        context_output=context_output,
        pfc_output=pfc_output,
        system_prompt=system_prompt,
        reply=reply,
        skipped=skipped,
        scene=scene,
    )
    write_last_context(record)

    path = os.path.join(RUN_DIR, "turns.jsonl")
    os.makedirs(RUN_DIR, exist_ok=True)
    turn_row = {
        "ts": ts,
        "ts_human": record["ts_human"],
        "username": username,
        "source": source,
        "message": message,
        "encoder": encoder_output,
        "relationship_modifier": relationship_modifier,
        "sim_snapshot": decoder_snapshot,
        "body_state": body_state or {},
        "big5": big5,
        "assembly": record["assembly"],
        "insula": insula_output,
        "hippocampus": context_output,
        "pfc": pfc_output,
        "system_prompt": system_prompt,
        "reply": reply,
        "skipped": skipped,
        "scene": scene or {},
    }
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(turn_row) + "\n")
    except OSError as e:
        log("PIPELINE/LOG/ERR", str(e))


def _trim_and_save_window(window: list[dict]) -> None:
    if len(window) > _DECODER_WINDOW_MAX:
        window[:] = window[-_DECODER_WINDOW_MAX:]
    _save_decoder_window(window)


def erase_chat_history() -> dict:
    """
    Wipe conversation-facing history so the next turn starts fresh.
    Keeps: current chemistry, identity/MINA.md, and config.json.
    """
    from pathlib import Path
    from src.hippocampus.hippocampus import wipe_accumulated_memory

    removed: list[str] = []
    run = Path(RUN_DIR)
    targets = [
        run / "decoder_window.json",
        run / "prior_emotional_state.json",
        run / "scene_context.json",
        run / "turns.jsonl",
        run / "last_context.json",
        run / "last_context.md",
        run / "sliding_seq.json",
        run / "freetime_log.jsonl",
        run / "last_freetime.json",
        run / "last_freetime.md",
        run / "consolidation_state.json",
        run / "stream.jsonl",
        run / "events.jsonl",
        run / "history.jsonl",
        run / "obs.jsonl",
        run / "token_stats.json",
    ]
    for path in targets:
        try:
            if path.exists():
                path.unlink()
                removed.append(path.name)
        except OSError as e:
            log("PIPELINE/ERASE", f"{path.name}: {e}")

    for path in run.glob("conversation-*.jsonl"):
        try:
            path.unlink()
            removed.append(path.name)
        except OSError as e:
            log("PIPELINE/ERASE", f"{path.name}: {e}")

    photos = run / "chat-images"
    if photos.is_dir():
        import shutil
        try:
            shutil.rmtree(photos)
            removed.append("chat-images")
        except OSError as e:
            log("PIPELINE/ERASE", f"chat-images: {e}")

    try:
        removed.extend(wipe_accumulated_memory())
    except Exception as e:
        log("PIPELINE/ERASE", f"memory: {e}")

    try:
        from src.application.infra import ui_chat
        ui_chat.clear_messages()
        removed.append("ui_chat")
    except Exception as e:
        log("PIPELINE/ERASE", f"ui_chat: {e}")

    log("PIPELINE", f"Chat history erased: {', '.join(removed) or '(nothing)'}")
    return {"ok": True, "removed": removed}


async def _sliding_rag_write_async(window: list[dict]) -> None:
    try:
        from src.hippocampus.hippocampus import sliding_rag_write
        await asyncio.to_thread(sliding_rag_write, window)
    except Exception as e:
        log("PIPELINE/RAG/ERR", str(e))
