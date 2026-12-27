"""
StreamBus — unified live event stream for the UI.

emit() appends a JSON line to run/stream.jsonl (cross-process IPC for SSE)
and calls any in-process handlers. Rotates stream.jsonl periodically so it
cannot grow unbounded over long-running daemons.
"""
from __future__ import annotations

import contextvars
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from src.config.config import RUN_DIR

_STREAM_FILE = Path(RUN_DIR) / "stream.jsonl"
_MAX_LINES = 2000
_TRIM_CHECK_EVERY = 200
_trace_id: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")


@dataclass
class StreamEvent:
    type: str
    payload: dict
    trace_id: str = ""
    ts: float = field(default_factory=time.time)


class StreamBus:
    def __init__(self) -> None:
        self._handlers: list[Callable[[StreamEvent], None]] = []
        self._io_lock = threading.Lock()
        self._writes = 0

    def register(self, handler: Callable[[StreamEvent], None]) -> None:
        self._handlers.append(handler)

    def unregister(self, handler: Callable[[StreamEvent], None]) -> None:
        try:
            self._handlers.remove(handler)
        except ValueError:
            pass

    def set_trace(self, tid: str) -> None:
        _trace_id.set(tid)

    def new_trace(self) -> str:
        tid = str(uuid.uuid4())
        _trace_id.set(tid)
        return tid

    def emit(self, type: str, payload: dict) -> None:
        event = StreamEvent(type=type, payload=payload, trace_id=_trace_id.get())
        line = json.dumps({
            "type": event.type,
            "trace_id": event.trace_id,
            "ts": event.ts,
            "payload": event.payload,
        })
        try:
            with self._io_lock:
                _STREAM_FILE.parent.mkdir(parents=True, exist_ok=True)
                with open(_STREAM_FILE, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                self._writes += 1
                if self._writes >= _TRIM_CHECK_EVERY:
                    self._writes = 0
                    self._trim_unlocked()
        except Exception:
            pass
        for handler in list(self._handlers):
            try:
                handler(event)
            except Exception:
                pass

    def _trim_unlocked(self) -> None:
        try:
            lines = _STREAM_FILE.read_text(encoding="utf-8").splitlines()
            if len(lines) > _MAX_LINES:
                _STREAM_FILE.write_text(
                    "\n".join(lines[-_MAX_LINES:]) + "\n",
                    encoding="utf-8",
                )
        except Exception:
            pass


stream_bus = StreamBus()
