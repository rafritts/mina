"""
LLM client — headless Antigravity CLI (`agy`) backed by Gemini Helium
(with optional legacy Grok Build CLI fallback via `MINA_LLM_BACKEND=grok`).

All modules import chat_create() from here.

Antigravity (`agy`) transport (default):
- Streams the prompt via stdin (`--input-format stream-json --output-format stream-json`)
  so large prompts never hit OS ARG_MAX limits and no temp prompt files are required.
- Pins Gemini Helium (`gemini-helium-{low|medium|high|xhigh}` from `config.json`
  `reasoning_effort`, overrideable via `MINA_AGY_MODEL` / `AGY_MODEL` or `config.json`
  `"model"`).
- Locks down built-in CLI tools & MCP servers per invocation via inline `--settings`
  (`toolPermission: "strict"`, `agentMode: ""`, `sharedServer: "off"`, explicit
  `permissions.deny` across command/file/url/mcp) and runs in isolated `~/.mina/oneshot`.
- Uses `--json-schema` for concrete schemas (such as `_MOUTH_SCHEMA`), while generic
  `response_format={"type": "json_object"}` calls rely on strict JSON prompting
  (avoiding Gemini's empty-object collapse on propertyless `{"type": "object"}` schemas).
- Deletes each ephemeral `conversation_id` afterward via `agy conversations clean --yes`
  so Mina never clutters the user's conversation history.

chat_create() accepts OpenAI-style kwargs and returns an OpenAI-compatible
response object so all call sites stay unchanged.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from src.application.infra.plain_text import strip_image_markup
from src.config.config import (
    API_KEY,
    BASE_URL,
    MODEL,
    load_config,
    load_reasoning_effort,
)

__all__ = [
    "get_client",
    "chat_create",
    "MODEL",
    "BASE_URL",
    "API_KEY",
    "llm_backend",
    "agy_bin",
    "grok_bin",
    "resolve_agy_model",
    "LLMCLIError",
    "AgyCLIError",
    "GrokCLIError",
]

_SAFE_CONV_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL)
_AGY_CLEAN_LOCK = threading.Lock()

_LEGACY_MODEL_PLACEHOLDERS = frozenset({
    "",
    "gemini-helium",
    "grok-4.3",
    "grok-4-1-fast-reasoning",
    "sk-placeholder",
})


# ---------------------------------------------------------------------------
# Provider selection & paths
# ---------------------------------------------------------------------------

def llm_backend() -> str:
    """Return active headless CLI backend: 'agy' (default) or 'grok'."""
    raw = os.getenv("MINA_LLM_BACKEND")
    if not raw:
        cfg_val = load_config().get("llm_backend")
        raw = str(cfg_val) if cfg_val else "agy"
    backend = raw.strip().lower()
    return "grok" if backend == "grok" else "agy"


def agy_bin() -> str:
    if os.getenv("AGY_BIN"):
        return os.environ["AGY_BIN"]
    which = shutil.which("agy")
    if which:
        return which
    for candidate in (
        Path("/opt/homebrew/bin/agy"),
        Path("/usr/local/bin/agy"),
        Path.home() / ".local" / "bin" / "agy",
    ):
        if candidate.is_file():
            return str(candidate)
    return "agy"


def grok_bin() -> str:
    if os.getenv("GROK_BIN"):
        return os.environ["GROK_BIN"]
    home = Path.home() / ".grok" / "bin" / "grok"
    if home.is_file():
        return str(home)
    which = shutil.which("grok")
    if which:
        return which
    return "grok"


def oneshot_cwd() -> Path:
    """Isolated cwd outside the git tree so project AGENTS.md / rules are never loaded."""
    raw = os.getenv("MINA_ONESHOT_CWD") or os.getenv("MINA_GROK_CWD")
    if raw:
        d = Path(raw).expanduser().resolve()
    else:
        d = Path.home() / ".mina" / "oneshot"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _normalize_helium_slug(slug: str, effort: str) -> str:
    s = slug.strip()
    if s.lower() in ("gemini-helium", "helium"):
        return f"gemini-helium-{effort}"
    return s


def resolve_agy_model(model: str | None = None) -> str:
    """
    Resolve the `agy --model` slug for this call.

    Precedence:
      1. `MINA_AGY_MODEL` or `AGY_MODEL` env var
      2. `config.json` `"model"` key (when set and non-placeholder)
      3. Explicit caller `model` arg if it names a concrete `agy` slug
         (not `"gemini-helium"` or legacy Grok placeholders)
      4. `gemini-helium-{reasoning_effort}` from `config.json` (default `gemini-helium-low`)
    """
    effort = load_reasoning_effort()

    env_model = os.getenv("MINA_AGY_MODEL") or os.getenv("AGY_MODEL")
    if env_model and env_model.strip():
        return _normalize_helium_slug(env_model, effort)

    cfg_model = load_config().get("model")
    if isinstance(cfg_model, str) and cfg_model.strip():
        cleaned = cfg_model.strip()
        if cleaned.lower() not in _LEGACY_MODEL_PLACEHOLDERS:
            return _normalize_helium_slug(cleaned, effort)

    if model and isinstance(model, str):
        cleaned = model.strip()
        if cleaned.lower() not in _LEGACY_MODEL_PLACEHOLDERS and not cleaned.lower().startswith("grok"):
            return _normalize_helium_slug(cleaned, effort)

    return f"gemini-helium-{effort}"


def _timeout_sec() -> float:
    raw = os.getenv("MINA_AGY_TIMEOUT_MS") or os.getenv("MINA_GROK_TIMEOUT_MS") or "180000"
    try:
        ms = int(raw)
    except ValueError:
        ms = 180_000
    return max(5.0, ms / 1000.0)


def _agy_oneshot_settings() -> dict[str, Any]:
    """
    Strict per-invocation `agy --settings` override.

    Blocks all built-in shell, filesystem, URL, browser, and MCP tools (including
    Mina's own MCP server) so headless LLM calls remain pure text/JSON completions.
    """
    return {
        "agentMode": "",
        "toolPermission": "strict",
        "sharedServer": "off",
        "notifications": False,
        "showTips": False,
        "showFeedbackSurvey": False,
        "disableSlashCommands": True,
        "permissions": {
            "allow": [],
            "deny": [
                "command(*)",
                "read_file(*)",
                "write_file(*)",
                "read_url(*)",
                "execute_url(*)",
                "download_url(*)",
                "mcp(*)",
            ],
        },
    }


def _agy_child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("CI", "1")
    env["AGY_CLI_GRAPHICS"] = "off"
    env["AGY_CLI_OSC94"] = "off"
    for key in ("XAI_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL"):
        env.pop(key, None)
    return env


def _discard_agy_conversation(conversation_id: str | None, bin_path: str | None = None) -> None:
    """
    Delete a completed oneshot conversation from `agy`'s local store so Mina
    does not clutter the user's conversation list or disk space.
    """
    if not conversation_id or not isinstance(conversation_id, str):
        return
    cid = conversation_id.strip()
    if not _SAFE_CONV_ID_RE.match(cid):
        return
    try:
        with _AGY_CLEAN_LOCK:
            subprocess.run(
                [bin_path or agy_bin(), "conversations", "clean", "--yes", cid],
                capture_output=True,
                text=True,
                timeout=10,
            )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Legacy Grok Build CLI helpers (optional fallback via MINA_LLM_BACKEND=grok)
# ---------------------------------------------------------------------------

def oneshot_grok_home() -> Path:
    """
    Mina-only Grok data dir for headless oneshots.

    Interactive `grok` still uses ~/.grok. Only the child process env gets
    GROK_HOME pointed here so session JSONL piles up under ~/.mina, not in
    the user's main session browser.
    """
    if os.getenv("MINA_GROK_HOME"):
        d = Path(os.environ["MINA_GROK_HOME"]).expanduser().resolve()
    else:
        d = Path.home() / ".mina" / "grok"
    d.mkdir(parents=True, exist_ok=True)
    _bootstrap_mina_grok_home(d)
    return d


def _user_grok_home() -> Path:
    """Where interactive Grok keeps auth/config (not Mina's isolated home)."""
    raw = os.getenv("GROK_HOME")
    if raw:
        return Path(raw).expanduser().resolve()
    return Path.home() / ".grok"


def _link_or_copy(src: Path, dst: Path) -> None:
    """
    Ensure dst provides src's content without clobbering a real local file.

    Grok CLI updates auth.json via atomic rename, which can break a symlink
    inside MINA_GROK_HOME and leave a 2-byte `{}` stub behind. Repair empty
    stubs automatically when src has real content.
    """
    if not src.is_file():
        return
    try:
        if dst.is_symlink():
            if dst.resolve() == src.resolve():
                return
            dst.unlink()
        elif dst.exists():
            try:
                if dst.stat().st_size <= 4 and src.stat().st_size > 4:
                    dst.unlink()
                else:
                    return  # user-supplied file in MINA_GROK_HOME — leave it
            except OSError:
                return
        dst.symlink_to(src)
    except OSError:
        try:
            if dst.is_symlink() or not dst.exists():
                shutil.copy2(src, dst)
        except OSError:
            pass


def _bootstrap_mina_grok_home(mina_home: Path) -> None:
    """Share CLI login + config from the real Grok home; keep sessions local."""
    user = _user_grok_home()
    if user.resolve() == mina_home.resolve():
        return
    for name in ("auth.json", "config.toml"):
        _link_or_copy(user / name, mina_home / name)
    (mina_home / "sessions").mkdir(parents=True, exist_ok=True)


def _grok_child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("CI", "1")
    # Isolate session storage to Mina only — never touch interactive ~/.grok sessions.
    env["GROK_HOME"] = str(oneshot_grok_home())
    for key in ("XAI_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL"):
        env.pop(key, None)
    return env


def _discard_oneshot_session(session_id: str | None, grok_home: Path) -> None:
    """Remove a headless Grok oneshot session directory after parse."""
    if not session_id or not isinstance(session_id, str):
        return
    sid = session_id.strip()
    if not sid or ".." in sid or "/" in sid or "\\" in sid:
        return
    sessions = grok_home / "sessions"
    if not sessions.is_dir():
        return
    try:
        groups = list(sessions.iterdir())
    except OSError:
        return
    for group in groups:
        if not group.is_dir():
            continue
        target = group / sid
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            return


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------

def _content_to_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return strip_image_markup(content)
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                parts.append(str(block))
                continue
            btype = block.get("type")
            if btype == "text":
                parts.append(str(block.get("text") or ""))
            elif btype == "image_url":
                continue
            else:
                parts.append(str(block))
        return strip_image_markup("\n".join(p for p in parts if p))
    return strip_image_markup(str(content))


def _format_messages_body(messages: list[dict]) -> str:
    systems: list[str] = []
    turns: list[str] = []
    for m in messages:
        role = (m.get("role") or "user").lower()
        text = _content_to_text(m.get("content"))
        if role == "system":
            if text.strip():
                systems.append(text.strip())
            continue
        if role == "assistant":
            block = text.strip()
            tcs = m.get("tool_calls") or []
            if tcs:
                tc_lines = []
                for tc in tcs:
                    fn = tc.get("function") or {}
                    tc_lines.append(
                        f"- id={tc.get('id', '')} name={fn.get('name', '')} "
                        f"arguments={fn.get('arguments', '{}')}"
                    )
                tool_block = "tool_calls:\n" + "\n".join(tc_lines)
                block = f"{block}\n{tool_block}".strip() if block else tool_block
            if block:
                turns.append(f"ASSISTANT:\n{block}")
        elif role == "tool":
            tid = m.get("tool_call_id") or ""
            turns.append(f"TOOL_RESULT id={tid}:\n{text}")
        else:
            turns.append(f"USER:\n{text}")

    parts: list[str] = []
    if systems:
        parts.append("## Instructions")
        parts.append("\n\n".join(systems))
        parts.append("")
    parts.append("## Input")
    if turns:
        parts.append("\n\n".join(turns))
    else:
        parts.append("(empty)")
    return "\n".join(parts)


def _tools_section(tools: list[dict]) -> str:
    """Describe host-owned function tools for the model (not CLI builtin tools)."""
    specs = []
    for t in tools:
        if not isinstance(t, dict):
            continue
        fn = t.get("function") or t
        specs.append({
            "name": fn.get("name", ""),
            "description": fn.get("description", ""),
            "parameters": fn.get("parameters") or {},
        })
    return (
        "## Host tools\n"
        "You cannot invoke CLI shell, file, web, or MCP tools. Put the full reply the user "
        "reads in content in the same object as any tool_calls. The host shows that "
        "text, then runs the tools. Never leave content empty.\n\n"
        + json.dumps(specs, indent=2)
    )


_NAME_CLOTHING_ITEM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "clothing": {"type": "string"},
    },
    "required": ["name", "clothing"],
}

_NAME_POSITION_ITEM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "position": {"type": "string"},
    },
    "required": ["name", "position"],
}

_WHEN_WHAT_ITEM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "when": {"type": "string"},
        "what": {"type": "string"},
    },
    "required": ["when", "what"],
}

# Mouth reply: voice + optional host tools + live scene snapshot.
_MOUTH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "content": {
            "type": ["string", "null"],
            "description": (
                "What the user reads (Mina's voice). Always the full reply, including "
                "when tool_calls is non-empty. Alias: response_in_mina_voice."
            ),
        },
        "response_in_mina_voice": {
            "type": ["string", "null"],
            "description": "Alias for content — Mina's spoken/text reply.",
        },
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "arguments": {
                        "type": "object",
                        "description": "Tool arguments as a JSON object (not a string).",
                    },
                },
                "required": ["name", "arguments"],
            },
            "description": (
                "Host tool calls for this reply, in the same object as content. "
                "Empty array when there is no tool call. There is no image tool."
            ),
        },
        "scene_time": {
            "type": "string",
            "description": "Soft fiction Now (phase/day/place). Empty only for pure logistics.",
        },
        "timeline": {
            "type": "array",
            "items": _WHEN_WHAT_ITEM,
            "description": "Past→now beats that still matter for continuity (max ~12).",
        },
        "plans": {
            "type": "array",
            "items": _WHEN_WHAT_ITEM,
            "description": "Open future commitments relative to scene_time (max 6).",
        },
        "current_clothing_scene_members": {
            "type": "array",
            "items": _NAME_CLOTHING_ITEM,
            "description": "Full clothing/presentation snapshot of people in scene.",
        },
        "current_position_in_scene": {
            "type": "array",
            "items": _NAME_POSITION_ITEM,
            "description": "Full body-placement snapshot of people in scene.",
        },
    },
    "required": ["tool_calls"],
}

# Back-compat name used by older call sites.
_TOOL_CALL_SCHEMA = _MOUTH_SCHEMA


def _build_prompt(
    messages: list[dict],
    tools: list[dict] | None,
    *,
    mouth: bool = False,
    json_object: bool = False,
) -> str:
    if mouth or tools:
        preamble = (
            "Follow the instructions exactly. Do not use any CLI filesystem, shell, "
            "web, or MCP tools. Reply only with the structured JSON required by the schema."
        )
        body = _format_messages_body(messages)
        parts = [preamble, ""]
        if tools:
            parts.extend([_tools_section(tools), ""])
        elif mouth:
            parts.extend([
                "## Host tools\n"
                "No host tools this turn. Set tool_calls to []. "
                "You cannot send images. Do not write image markdown or image URLs. "
                "Put the user-facing reply in content (or response_in_mina_voice). "
                "Always include scene fields on the final reply.",
                "",
            ])
        parts.append(body)
        return "\n".join(parts)

    if json_object:
        preamble = (
            "Follow the instructions exactly. Do not call any tools. "
            "Reply with ONLY a single valid JSON object matching the instructions — "
            "no markdown code fences, no preamble, no trailing commentary."
        )
    else:
        preamble = (
            "Follow the instructions exactly. Do not call any tools. "
            "Reply with only the requested output — no preamble."
        )
    return "\n".join([preamble, "", _format_messages_body(messages)])


# ---------------------------------------------------------------------------
# OpenAI-compatible response wrappers
# ---------------------------------------------------------------------------

class _FunctionCall:
    __slots__ = ("name", "arguments")

    def __init__(self, name: str, arguments: str):
        self.name = name
        self.arguments = arguments


class _ToolCall:
    __slots__ = ("id", "type", "function")

    def __init__(self, id_: str, name: str, arguments: str):
        self.id = id_
        self.type = "function"
        self.function = _FunctionCall(name, arguments)


class _Message:
    __slots__ = ("content", "tool_calls", "mouth")

    def __init__(
        self,
        content: str,
        tool_calls: list[_ToolCall] | None,
        mouth: dict | None = None,
    ):
        self.content = content
        self.tool_calls = tool_calls
        self.mouth = mouth  # full structured mouth object when present


class _Choice:
    __slots__ = ("message", "finish_reason")

    def __init__(
        self,
        content: str,
        tool_calls: list[_ToolCall] | None,
        mouth: dict | None = None,
    ):
        self.message = _Message(content, tool_calls, mouth)
        self.finish_reason = "tool_calls" if tool_calls else "stop"


class _Usage:
    __slots__ = (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "reasoning_tokens",
        "cached_prompt_text_tokens",
    )

    def __init__(self, usage: dict | None):
        u = usage or {}
        self.prompt_tokens = int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
        self.completion_tokens = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
        self.total_tokens = int(u.get("total_tokens") or (self.prompt_tokens + self.completion_tokens))
        self.reasoning_tokens = int(u.get("thinking_tokens") or u.get("reasoning_tokens") or 0)
        self.cached_prompt_text_tokens = int(
            u.get("cache_read_tokens")
            or u.get("cache_read_input_tokens")
            or u.get("cached_prompt_text_tokens")
            or 0
        )


class _CompatResponse:
    """OpenAI ChatCompletion-shaped response from a headless CLI run."""

    __slots__ = ("choices", "usage", "raw")

    def __init__(
        self,
        content: str,
        tool_calls: list[_ToolCall] | None,
        usage: dict | None,
        raw: dict | None = None,
        mouth: dict | None = None,
    ):
        self.choices = [_Choice(content, tool_calls, mouth)]
        self.usage = _Usage(usage)
        self.raw = raw


# ---------------------------------------------------------------------------
# Errors & output parsing
# ---------------------------------------------------------------------------

class LLMCLIError(RuntimeError):
    def __init__(self, message: str, code: str = "exit"):
        super().__init__(message)
        self.code = code


class AgyCLIError(LLMCLIError):
    pass


class GrokCLIError(LLMCLIError):
    pass


def _strip_json_fences(text: str) -> str:
    """Unwrap ```json ... ``` fences when a model wraps JSON output in markdown."""
    s = text.strip()
    m = _CODE_FENCE_RE.match(s)
    if m:
        return m.group(1).strip()
    return s


def _extract_structured(payload: dict) -> dict | list | None:
    for key in ("structured_output", "structuredOutput"):
        val = payload.get(key)
        if isinstance(val, (dict, list)):
            return val
    return None


def parse_agy_stream_output(stdout: str) -> tuple[dict, str | None]:
    """
    Parse `agy --output-format stream-json` NDJSON (or single `--output-format json`
    envelope) into `(result_payload, conversation_id)`.
    """
    trimmed = stdout.strip()
    if not trimmed:
        return {}, None

    conv_id: str | None = None
    result_payload: dict | None = None
    delta_chunks: list[str] = []

    for raw_line in trimmed.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        if isinstance(obj.get("conversation_id"), str) and obj["conversation_id"].strip():
            conv_id = obj["conversation_id"].strip()

        ev = obj.get("event")
        if ev == "result" and isinstance(obj.get("result"), dict):
            result_payload = obj["result"]
            rcid = result_payload.get("conversation_id")
            if isinstance(rcid, str) and rcid.strip():
                conv_id = rcid.strip()
        elif ev == "step_update" and isinstance(obj.get("step_update"), dict):
            su = obj["step_update"]
            scid = su.get("conversation_id")
            if isinstance(scid, str) and scid.strip():
                conv_id = scid.strip()
            if su.get("step_type") == "agent_response" and isinstance(su.get("text_delta"), str):
                delta_chunks.append(su["text_delta"])
        elif ev is None and ("status" in obj or "response" in obj or "structured_output" in obj):
            # Single JSON envelope (`--output-format json`)
            result_payload = obj

    if result_payload is not None:
        return result_payload, conv_id

    try:
        obj = json.loads(trimmed)
        if isinstance(obj, dict):
            rcid = obj.get("conversation_id")
            if isinstance(rcid, str) and rcid.strip():
                conv_id = rcid.strip()
            return obj, conv_id
    except json.JSONDecodeError:
        pass

    if delta_chunks:
        return {"response": "".join(delta_chunks)}, conv_id
    return {"response": trimmed}, conv_id


def parse_grok_json_output(stdout: str) -> dict:
    """
    Parse `grok --output-format json` stdout.
    Prefers last JSON object line; falls back to full stdout parse.
    """
    trimmed = stdout.strip()
    if not trimmed:
        return {}
    lines = trimmed.split("\n")
    for line in reversed(lines):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    try:
        obj = json.loads(trimmed)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    return {"text": trimmed}


def _extract_text(payload: dict) -> str:
    so = _extract_structured(payload)
    if isinstance(so, (dict, list)):
        # If tool-call envelope, handled separately by _parse_tool_envelope.
        if isinstance(so, dict) and "tool_calls" in so:
            return ""
        return json.dumps(so, ensure_ascii=False)
    for key in ("response", "text", "result"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val
    return ""


def _voice_from_mouth(data: dict) -> str:
    """User-facing voice from mouth JSON (content or response_in_mina_voice)."""
    for key in ("content", "response_in_mina_voice"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val
        if val is not None and not isinstance(val, str) and val != "":
            return str(val)
    return ""


def _parse_tool_envelope(payload: dict) -> tuple[str, list[_ToolCall] | None, dict | None]:
    """
    Return (content, tool_calls, raw_mouth_dict) from structured mouth/tool output.
    raw_mouth_dict is the full parsed object when available (for scene fields).
    """
    so = _extract_structured(payload)
    data = so if isinstance(so, dict) else None
    if data is None:
        raw_text = _extract_text(payload).strip()
        if not raw_text:
            return "", None, None
        cleaned = _strip_json_fences(raw_text)
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError:
            return raw_text, None, None
    if not isinstance(data, dict):
        return _extract_text(payload), None, None

    content = _voice_from_mouth(data)

    raw_tcs = data.get("tool_calls") or []
    if not isinstance(raw_tcs, list) or not raw_tcs:
        return content, None, data

    tool_calls: list[_ToolCall] = []
    for tc in raw_tcs:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "")
        if not name:
            continue
        args = tc.get("arguments", {})
        if isinstance(args, str):
            args_str = args
        else:
            args_str = json.dumps(args if args is not None else {}, ensure_ascii=False)
        tool_calls.append(
            _ToolCall(id_=f"call_{uuid.uuid4().hex[:12]}", name=name, arguments=args_str)
        )
    return content, tool_calls or None, data


# ---------------------------------------------------------------------------
# Antigravity CLI oneshot runner (primary)
# ---------------------------------------------------------------------------

def _schema_has_concrete_properties(json_schema: dict | None) -> bool:
    """
    Return True when json_schema defines concrete properties (or non-object type).
    Gemini structured output collapses bare `{"type": "object"}` with no properties
    into `{}`; only enforce `--json-schema` when a real schema is provided.
    """
    if not isinstance(json_schema, dict):
        return False
    if json_schema.get("type") != "object":
        return True
    props = json_schema.get("properties")
    return isinstance(props, dict) and bool(props)


def run_agy_oneshot(
    prompt: str,
    *,
    json_schema: dict | None = None,
    model: str | None = None,
    timeout_sec: float | None = None,
) -> dict:
    """
    Spawn headless `agy` for a single completion via stdin/stdout stream-json.
    Returns the terminal `result` JSON envelope and deletes the ephemeral conversation.
    """
    cwd = oneshot_cwd()
    bin_path = agy_bin()
    timeout = timeout_sec if timeout_sec is not None else _timeout_sec()
    child_env = _agy_child_env()
    model_slug = resolve_agy_model(model)

    schema_dir: str | None = None
    conv_id: str | None = None
    try:
        args = [
            bin_path,
            "--model", model_slug,
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--disable-slash-commands",
            "--print-timeout", f"{max(5, int(timeout))}s",
            "--settings", json.dumps(_agy_oneshot_settings(), separators=(",", ":")),
        ]
        if _schema_has_concrete_properties(json_schema):
            schema_dir = tempfile.mkdtemp(prefix="mina-agy-schema-")
            schema_file = os.path.join(schema_dir, "schema.json")
            with open(schema_file, "w", encoding="utf-8") as f:
                json.dump(json_schema, f)
            args.extend(["--json-schema", schema_file])

        stdin_payload = json.dumps(
            {"event": "user", "message": {"content": prompt}},
            ensure_ascii=False,
        ) + "\n"

        try:
            proc = subprocess.run(
                args,
                input=stdin_payload,
                cwd=str(cwd),
                env=child_env,
                capture_output=True,
                text=True,
                timeout=timeout + 10.0,
            )
        except FileNotFoundError as e:
            raise AgyCLIError(
                f"agy binary not found ({bin_path}). Install Antigravity CLI and sign in with `agy login`.",
                "spawn",
            ) from e
        except subprocess.TimeoutExpired as e:
            raise AgyCLIError(f"agy timed out after {timeout:.0f}s", "timeout") from e

        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        payload, conv_id = parse_agy_stream_output(stdout)

        status = str(payload.get("status") or "").upper()
        err_msg = str(payload.get("error") or "").strip()
        if status and status != "SUCCESS":
            detail = err_msg or (stderr.strip() or stdout.strip())[-500:]
            raise AgyCLIError(
                f"agy returned status={status}{(': ' + detail) if detail else ''}",
                status.lower(),
            )

        has_body = bool(_extract_text(payload).strip()) or (_extract_structured(payload) is not None)
        if proc.returncode != 0 and not has_body:
            tail = (err_msg or stderr.strip() or stdout.strip())[-500:]
            raise AgyCLIError(
                f"agy exited {proc.returncode}{(': ' + tail) if tail else ''}",
                "exit",
            )
        if not has_body:
            raise AgyCLIError("agy returned empty output", "empty")

        return payload
    finally:
        if conv_id:
            _discard_agy_conversation(conv_id, bin_path=bin_path)
        if schema_dir:
            shutil.rmtree(schema_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Legacy Grok Build CLI oneshot runner (fallback when MINA_LLM_BACKEND=grok)
# ---------------------------------------------------------------------------

def run_grok_oneshot(
    prompt: str,
    *,
    json_schema: dict | None = None,
    model: str | None = None,
    max_turns: int = 1,
    timeout_sec: float | None = None,
) -> dict:
    """
    Spawn headless grok for a single completion. Returns parsed JSON object.
    Uses --prompt-file always (never --single argv) to avoid E2BIG.
    Child GROK_HOME is Mina-scoped; session dir is deleted after success.
    """
    cwd = oneshot_cwd()
    grok_home = oneshot_grok_home()
    bin_path = grok_bin()
    timeout = timeout_sec if timeout_sec is not None else _timeout_sec()
    child_env = _grok_child_env()

    prompt_dir = tempfile.mkdtemp(prefix="mina-oneshot-")
    prompt_file = os.path.join(prompt_dir, "prompt.txt")
    try:
        with open(prompt_file, "w", encoding="utf-8") as f:
            f.write(prompt)

        args = [
            bin_path,
            "--prompt-file", prompt_file,
            "--cwd", str(cwd),
            "--output-format", "json",
            "--permission-mode", "bypassPermissions",
            "--max-turns", str(max(1, max_turns)),
            "--verbatim",
            "--no-subagents",
            "--disable-web-search",
            "--tools", "todo_write",
            "--disallowed-tools", "todo_write,search_tool,use_tool,Agent",
        ]
        if json_schema is not None:
            args.extend(["--json-schema", json.dumps(json_schema)])
        args.extend(["--reasoning-effort", load_reasoning_effort()])
        grok_model = os.getenv("GROK_MODEL") or None
        if grok_model:
            args.extend(["--model", grok_model])

        try:
            proc = subprocess.run(
                args,
                cwd=str(cwd),
                env=child_env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError as e:
            raise GrokCLIError(
                f"grok binary not found ({bin_path}). Install Grok Build CLI and log in.",
                "spawn",
            ) from e
        except subprocess.TimeoutExpired as e:
            raise GrokCLIError(f"grok timed out after {timeout:.0f}s", "timeout") from e

        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        payload = parse_grok_json_output(stdout)

        has_body = bool(_extract_text(payload).strip()) or (_extract_structured(payload) is not None)
        if proc.returncode != 0 and not has_body:
            tail = (stderr.strip() or stdout.strip())[-500:]
            raise GrokCLIError(
                f"grok exited {proc.returncode}{(': ' + tail) if tail else ''}",
                "exit",
            )
        if not has_body:
            raise GrokCLIError("grok returned empty output", "empty")

        sid = payload.get("sessionId") or payload.get("session_id")
        _discard_oneshot_session(sid if isinstance(sid, str) else None, grok_home)
        return payload
    finally:
        try:
            shutil.rmtree(prompt_dir, ignore_errors=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_client():
    """
    Legacy no-op. Previously returned xAI SDK Client.
    Kept so old imports do not crash; prefer chat_create().
    """
    raise RuntimeError(
        "get_client() removed — Mina uses headless Antigravity CLI (`agy`) via chat_create(). "
        "See src/application/infra/client.py."
    )


def chat_create(**kwargs) -> _CompatResponse:
    """
    OpenAI-compatible chat completion via headless `agy` (Gemini Helium by default)
    or legacy `grok` (when `MINA_LLM_BACKEND=grok`).

    Accepts the same kwargs as openai.chat.completions.create() and returns
    an object with choices[0].message.content / .tool_calls and .usage.

    Extra kwargs:
      mouth=True — force Mina mouth schema (voice + scene + optional tool_calls)
                   even when tools are empty.
      call_label — optional telemetry label for token_stats (e.g. 'encoder',
                   'insula', 'hippocampus', 'pfc', 'mouth').
    """
    model: str = kwargs.pop("model", MODEL)
    raw_messages: list[dict] = kwargs.pop("messages", []) or []
    tools_arg = kwargs.pop("tools", None)
    raw_tools: list[dict] = tools_arg if isinstance(tools_arg, list) else []
    mouth: bool = bool(kwargs.pop("mouth", False))
    call_label: str = str(kwargs.pop("call_label", "") or "").strip()
    kwargs.pop("tool_choice", None)
    kwargs.pop("temperature", None)  # CLI has no temperature
    kwargs.pop("max_tokens", None)   # CLI has no max_tokens
    response_format = kwargs.pop("response_format", None)
    kwargs.pop("reasoning_effort", None)  # config.json, not per call
    kwargs.pop("stream", None)
    kwargs.clear()

    use_mouth = mouth or bool(raw_tools)
    stats_label = call_label or ("mouth" if use_mouth else "llm")

    rf_type: str | None = None
    explicit_schema: dict | None = None
    if isinstance(response_format, str):
        rf_type = response_format
    elif isinstance(response_format, dict):
        rf_type = response_format.get("type")
        if rf_type == "json_schema":
            js = response_format.get("json_schema")
            if isinstance(js, dict) and isinstance(js.get("schema"), dict):
                explicit_schema = js["schema"]

    wants_json_object = (not use_mouth) and (rf_type == "json_object")

    prompt = _build_prompt(
        raw_messages,
        raw_tools if raw_tools else None,
        mouth=use_mouth,
        json_object=wants_json_object,
    )

    json_schema: dict | None = None
    if use_mouth:
        json_schema = _MOUTH_SCHEMA
    elif explicit_schema is not None:
        json_schema = explicit_schema
    elif wants_json_object:
        json_schema = {"type": "object"}

    backend = llm_backend()
    if backend == "grok":
        payload = run_grok_oneshot(
            prompt,
            json_schema=json_schema,
            model=model,
            max_turns=1,
        )
    else:
        payload = run_agy_oneshot(
            prompt,
            json_schema=json_schema,
            model=model,
        )

    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else None

    if use_mouth:
        content, tool_calls, mouth_obj = _parse_tool_envelope(payload)
        resp = _CompatResponse(
            content or "", tool_calls, usage, raw=payload, mouth=mouth_obj
        )
        _record_tokens(stats_label, resp)
        return resp

    text = _extract_text(payload)
    if not text:
        so = _extract_structured(payload)
        if isinstance(so, dict):
            text = json.dumps(so, ensure_ascii=False)
    if wants_json_object and text:
        text = _strip_json_fences(text)
    if not text:
        err_cls = GrokCLIError if backend == "grok" else AgyCLIError
        raise err_cls(f"{backend} returned empty text", "empty")
    resp = _CompatResponse(text, None, usage, raw=payload)
    _record_tokens(stats_label, resp)
    return resp


def _record_tokens(label: str, resp: _CompatResponse) -> None:
    try:
        from src.application.infra import token_stats
        token_stats.record_response(label, resp)
    except Exception:
        pass
