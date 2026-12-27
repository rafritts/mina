"""
Session token usage tracker.

Thread-safe with atomic writes. Tracks per-turn breakdowns
(input / output / reasoning / cached) for every LLM call label, plus
session-wide totals and a rolling turn log.

Written after each LLM call via record_response().
Read by gateway via GET /api/tokens.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from src.config.config import RUN_DIR

_STATS_FILE = Path(RUN_DIR) / "token_stats.json"
_TURN_LOG_MAX = 100
_lock = threading.Lock()


def _empty_call() -> dict:
    return {"input": 0, "output": 0, "reasoning": 0, "cached": 0}


def _sum_calls(calls: dict) -> dict:
    totals = _empty_call()
    for c in calls.values():
        for k in totals:
            totals[k] += c.get(k, 0)
    return totals


def _fresh() -> dict:
    return {
        "session_start": time.time(),
        "turns": 0,
        "total_input": 0,
        "total_output": 0,
        "total_reasoning": 0,
        "total_cached": 0,
        "by_label": {},
        "current_turn": {},
        "turn_log": [],
    }


def reset() -> None:
    """Initialize fresh session stats."""
    with _lock:
        _save_unlocked(_fresh())


def record_response(label: str, response) -> None:
    """Extract token counts from an API response object and record them."""
    usage = getattr(response, "usage", None)
    if not usage:
        return

    input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)

    reasoning = int(getattr(usage, "reasoning_tokens", 0) or 0)
    if not reasoning:
        comp_details = getattr(usage, "completion_tokens_details", None)
        if comp_details:
            reasoning = int(getattr(comp_details, "reasoning_tokens", 0) or 0)

    cached = int(getattr(usage, "cached_prompt_text_tokens", 0) or 0)
    if not cached:
        prompt_details = getattr(usage, "prompt_tokens_details", None)
        if prompt_details:
            cached = int(getattr(prompt_details, "cached_tokens", 0) or 0)

    if not (input_tokens or output_tokens or reasoning or cached):
        return

    with _lock:
        stats = _load_unlocked()
        if stats.get("session_start") is None:
            stats["session_start"] = time.time()

        stats["total_input"] = stats.get("total_input", 0) + input_tokens
        stats["total_output"] = stats.get("total_output", 0) + output_tokens
        stats["total_reasoning"] = stats.get("total_reasoning", 0) + reasoning
        stats["total_cached"] = stats.get("total_cached", 0) + cached

        by_label: dict = stats.setdefault("by_label", {})
        entry = by_label.setdefault(label, _empty_call())
        entry["input"] += input_tokens
        entry["output"] += output_tokens
        entry["reasoning"] += reasoning
        entry["cached"] += cached

        current: dict = stats.setdefault("current_turn", {})
        cur = current.setdefault(label, _empty_call())
        cur["input"] += input_tokens
        cur["output"] += output_tokens
        cur["reasoning"] += reasoning
        cur["cached"] += cached

        _save_unlocked(stats)


def increment_turns() -> None:
    """Commit the current turn buffer to the turn log and start fresh."""
    with _lock:
        stats = _load_unlocked()
        turn_num = stats.get("turns", 0) + 1
        stats["turns"] = turn_num

        current = stats.get("current_turn", {})
        if current:
            entry = {
                "turn": turn_num,
                "ts": time.time(),
                "calls": current,
                "totals": _sum_calls(current),
            }
            tlog: list = stats.setdefault("turn_log", [])
            tlog.append(entry)
            if len(tlog) > _TURN_LOG_MAX:
                stats["turn_log"] = tlog[-_TURN_LOG_MAX:]

        stats["current_turn"] = {}
        _save_unlocked(stats)


def get() -> dict:
    with _lock:
        return _load_unlocked()


def _load_unlocked() -> dict:
    try:
        return json.loads(_STATS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {
            "session_start": None,
            "turns": 0,
            "total_input": 0,
            "total_output": 0,
            "total_reasoning": 0,
            "total_cached": 0,
            "by_label": {},
            "current_turn": {},
            "turn_log": [],
        }


def _save_unlocked(stats: dict) -> None:
    _STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STATS_FILE.with_name(f"{_STATS_FILE.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, _STATS_FILE)
