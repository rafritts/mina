"""
Context assembly — deterministic formatting of recent conversation window and
retrieved memory for the Hippocampus pillar.

Previously this made two extra LLM summarization passes right before the
Hippocampus pillar ran its own synthesis LLM call — adding 2 subprocess hops
per turn and introducing telephone-game distortion. Formatting the raw excerpts
deterministically gives Hippocampus cleaner ground truth and keeps the turn
pipeline at 5 LLM calls total (encoder → insula → hippocampus → pfc → mouth).
"""
from __future__ import annotations

import time


def assemble_window_context(decoder_window: list[dict], *, limit: int = 16) -> str:
    """Format the recent conversation window cleanly for Hippocampus."""
    if not decoder_window:
        return ""
    return _format_window(decoder_window[-limit:])


def format_recent_excerpt(decoder_window: list[dict], *, limit: int = 4) -> str:
    """Short recent exchange (last few turns) for context-aware Insula."""
    if not decoder_window:
        return ""
    return _format_window(decoder_window[-limit:], max_chars=260)


def assemble_rag_context(sliding_result: str, experiences_result: str) -> str:
    """Combine sliding and episodic RAG hits cleanly for Hippocampus."""
    parts: list[str] = []
    if sliding_result and sliding_result.strip():
        parts.append(f"[Recent recall]\n{sliding_result.strip()[:2000]}")
    if experiences_result and experiences_result.strip():
        parts.append(f"[Episodic memory]\n{experiences_result.strip()[:2000]}")
    return "\n\n".join(parts)


def _format_window(messages: list[dict], *, max_chars: int = 400) -> str:
    from src.brain.stage_direction import visible_speech

    now = time.time()
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if isinstance(content, list):
            content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
        if role == "user":
            spoken = visible_speech(content)
            if not spoken:
                continue
            content = spoken
        if role in ("user", "assistant") and content:
            label = "USER" if role == "user" else "MINA"
            text = str(content).strip()[:max_chars]
            ts = msg.get("ts")
            if isinstance(ts, (int, float)) and ts > 0:
                delta = max(0.0, now - float(ts))
                if delta < 90:
                    age = "now"
                elif delta < 3600:
                    age = f"{int(delta / 60)}m ago"
                elif delta < 86400:
                    age = f"{int(delta / 3600)}h ago"
                else:
                    age = f"{int(delta / 86400)}d ago"
                lines.append(f"[{age}] {label}: {text}")
            else:
                lines.append(f"{label}: {text}")
    return "\n".join(lines)
