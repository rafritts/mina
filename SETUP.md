# SETUP.md — Mina (for humans and LLM agents)

Operational setup for a working local Mina: chemistry sim + FastAPI + Next UI + headless Antigravity CLI (`agy`, Gemini Helium).

If anything here conflicts with `docs/architecture.md` or code under `src/`, **prefer the code** and update this file.

---

## Success criteria

You are done when all of the following hold:

1. `curl -sf http://127.0.0.1:5100/health` → `{"status":"ok"}` (or equivalent).
2. UI answers on `http://localhost:2050/` (or `MINA_UI_PORT`).
3. `agy` is available and signed in (`agy login` once).
4. A chat message in the UI returns a Mina reply (pipeline completes across the 5 pillars + mouth).
5. Optional but recommended: Ollama embeddings up so RAG is not empty.

---

## Prerequisites

| Dependency | Version / notes |
|------------|-----------------|
| OS | Linux (systemd user unit) or macOS (LaunchAgent `com.rafritts.mina`) |
| Python | **≥ 3.13** (see `.python-version`) |
| [uv](https://github.com/astral-sh/uv) | On `PATH` or common install paths (`~/.local/bin`, `~/.cargo/bin`) |
| Node.js + npm | **20+** |
| Antigravity CLI (`agy`) | Binary `agy` on `PATH` (e.g. `/opt/homebrew/bin/agy`), signed in via `agy login` |
| Ollama (recommended) | `http://localhost:11434`, model `embeddinggemma:latest` for Chroma embeddings |

Package manager rules for this monorepo:

- Python: **`uv sync` / `uv add`** — do not hand-edit `pyproject.toml` dependency lists unless the project already does so for a specific reason; prefer CLI.
- Node: **`npm install`** inside `ui/`.

---

## 1. Clone and Python deps

```bash
cd /path/to/mina
uv sync
```

Creates `.venv` and installs: FastAPI, uvicorn, chromadb, openai (client types / optional search), pillow, pytest, etc. **No Nori.**

---

## 2. Antigravity CLI auth (required for chat)

Turns use **headless `agy` oneshots** backed by **Gemini Helium** (`gemini-helium-{low|medium|high|xhigh}` from `config.json`'s `reasoning_effort`), not API keys in the child process.

```bash
# Sign in once if needed:
agy login
# Verify:
command -v agy && agy login --status
```

Isolation (already implemented in `src/application/infra/client.py`):

- Prompts stream via `--input-format stream-json --output-format stream-json` (stdin/stdout NDJSON — no `ARG_MAX` limits).
- Built-in CLI shell/file/web/MCP tools are denied per invocation via inline `--settings` (`toolPermission: "strict"`, `agentMode: ""`, `sharedServer: "off"`, explicit `permissions.deny`).
- Child cwd is `~/.mina/oneshot` so repo `AGENTS.md` / rules are not injected.
- Each ephemeral `conversation_id` is deleted immediately afterward via `agy conversations clean --yes <id>`.

Overrides (optional env):

| Variable | Default | Meaning |
|----------|---------|---------|
| `MINA_LLM_BACKEND` | `agy` | Headless CLI backend (`agy` or legacy `grok`) |
| `AGY_BIN` | auto-detect | Path to `agy` binary |
| `MINA_AGY_MODEL` / `AGY_MODEL` | `gemini-helium-{effort}` | Override `agy --model` slug |
| `MINA_ONESHOT_CWD` | `~/.mina/oneshot` | Oneshot working directory |
| `MINA_AGY_TIMEOUT_MS` | `180000` | Per-call timeout |

---

## 3. Optional `.env`

`.env` is gitignored. Create at repo root if needed:

```bash
# Optional — FREETIME web/x search only (not main chat pipeline)
# XAI_API_KEY=...

# Ports (also set by the user service: UI 2050, backend 5100)
# MINA_BACKEND_PORT=5100
# MINA_UI_PORT=2050
# MINA_BACKEND_HOST=127.0.0.1

# Optional model override (default resolves gemini-helium-{reasoning_effort})
# MINA_AGY_MODEL=gemini-helium-low
```

`main.py` loads `.env` before importing config-backed modules.

---

## 4. Local config

`config.json` is gitignored. Minimal example:

```json
{
  "username": "ryan"
}
```

`reasoning_effort` selects the Gemini Helium effort tier on every headless call (`low`, `medium`, `high`, or `xhigh` → `gemini-helium-{effort}`). Omitted or `none` means `low`.

Optional Big 5 overrides (0–100); omitted keys use defaults in `src/config/config.py`:

```json
{
  "username": "ryan",
  "reasoning_effort": "low",
  "big5": {
    "openness": 72,
    "conscientiousness": 55,
    "extraversion": 48,
    "agreeableness": 68,
    "neuroticism": 65
  }
}
```

`username` keys relationship files under `memory/relationships/`.

Optional personal identity: `identity/CUSTOMIZATION.md` (gitignored) is appended to identity context when present.

---

## 5. UI deps

```bash
cd ui
npm install
npm run build    # production
# or: npm run dev  # development on :2050
```

---

## 6. Install service + CLI

From repo root:

```bash
./scripts/install.sh
```

This:

1. `uv sync` + `ui` npm install/build
2. Writes `~/.config/mina/dir` (repo path) and `~/.config/mina/tools.env` (absolute `uv` / `npm`, service `PATH`, ports)
3. Symlinks `~/.local/bin/mina` → `scripts/mina`
4. Installs a **user** service that runs `scripts/run.sh` (backend **5100** + UI **2050**):
   - Linux: `~/.config/systemd/user/mina.service` (`systemctl --user`)
   - macOS: `~/Library/LaunchAgents/com.rafritts.mina.plist` (`launchctl`). `KeepAlive` is `SuccessfulExit=false` (not blanket true). Logs: `~/Library/Logs/mina.log`. `mina stop` is `launchctl bootout`.
5. Enables login autostart and starts, unless you only rewrite the service file:

```bash
./scripts/install.sh --setup-only   # service file + tools.env only
mina setup                          # same
```

The service does not read the shell rc. `PATH` is whatever install wrote. Re-run `mina setup` when Node, npm, or uv moves, then restart. `~/.local/bin` must be on the interactive `PATH` so the `mina` command resolves.

From a non-Aqua shell (SSH, Cursor remote, Keep), `launchctl bootstrap gui/$UID` can fail with error 5 (Input/output error). `mina start` retries that bootstrap through `osascript` in the logged-in Aqua session. `mina stop` and `restart` do the same for `bootout` and `kickstart` when those calls fail the same way. An already-loaded or already-unloaded job is not an error.

### CLI cheatsheet

```bash
mina help
mina start | stop | restart | status   # start/stop also start/stop Ollama (:11434)
mina enable | disable         # login autostart only; does not start or stop
mina logs [-f] [-n 200]       # journalctl on Linux; ~/Library/Logs/mina.log on macOS
mina rebuild                  # npm build + restart; prints build id
mina update                   # git pull + uv sync + npm install + build + restart
mina reset [--yes]            # chemistry baseline via API (keeps memory)
mina factory-reset [--yes]    # wipe run chat/sim/RAG state; restart
```

`start` waits until ready and does **not** print the build id. After `restart` / `rebuild` / `update` / `status`, the CLI prints two lines. Copy the first unchanged:

```text
GIVE THIS BUILD ID TO THE USER <id>
Build: {"id":"<id>","git":"<short>","builtAt":"<iso>"}
```

---

## 7. Run without the user service (dev)

Terminal A:

```bash
cd /path/to/mina
uv run python main.py
# Backend: http://0.0.0.0:5100
```

Terminal B:

```bash
cd /path/to/mina/ui
npm run dev
# UI: http://0.0.0.0:2050
```

Production-style without the user service:

```bash
./scripts/run.sh
# frees ports if needed; starts backend then npm run start
```

---

## 8. Ollama embeddings (RAG)

Hippocampus expects:

- Base URL: `http://localhost:11434`
- Model: `embeddinggemma:latest`

`mina start` starts Ollama before the backend and UI. `mina stop` stops it. `restart`, `rebuild`, and `update` make sure it is up before mina comes back. It is not a separate service entry. On macOS, Homebrew `ollama` is `brew services start ollama` / `brew services stop ollama`. On Linux, a systemd `ollama` unit is used when present, otherwise `ollama serve`. If Ollama is not installed, start warns and mina still comes up; embeddings stay empty.

```bash
ollama pull embeddinggemma:latest
curl -sf http://127.0.0.1:11434/api/tags
```

Without embeddings, consolidation/retrieval may error or return empty; the rest of the pipeline can still answer with thinner context.

---

## 9. Verify

```bash
# Backend
curl -sf http://127.0.0.1:5100/health

# State snapshot
curl -sf http://127.0.0.1:5100/api/state | head -c 400; echo

# UI
curl -sf -o /dev/null -w "%{http_code}\n" http://127.0.0.1:2050/

# Build id (production UI)
curl -sf http://127.0.0.1:2050/api/build; echo

# One chat turn (slow — full multi-pillar + mouth)
curl -s http://127.0.0.1:5100/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"ping"}]}' \
  | head -c 800; echo
```

Expect chat latency on the order of **~10–25 seconds** (encoder + 3 parallel pillars + mouth, each a headless `agy` Gemini Helium oneshot).

Check oneshot cleanup after a turn:

```bash
# Ephemeral Mina oneshot conversations are deleted automatically after each call:
agy conversations list
```

---

## 10. Runtime data (do not commit)

| Path | Contents |
|------|----------|
| `run/sim_state.json` | Live chemistry |
| `run/decoder_window.json` | Rolling message window |
| `run/scene_context.json` | Mouth-authored scene |
| `run/conversation-YYYY-MM-DD.jsonl` | Daily log |
| `run/last_context.json` / `.md` | Last pillar assembly dump |
| `run/history.jsonl`, `obs.jsonl`, … | Charts / observer |
| `memory/rag/` | Chroma DB |
| `memory/kag/` | Diary / knowledge |
| `memory/relationships/` | Per-user relationship MD |
| `.env`, `config.json`, `identity/CUSTOMIZATION.md` | Secrets / personal |

`mina factory-reset` clears most of `run/` + RAG (not `identity/MINA.md`).  
`mina reset` only resets chemistry via the live API.

---

## 11. Common failures

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| 503 on chat | Sim not set / backend not `main.py` | Start via `main.py` or `mina start`, not bare uvicorn without `set_sim` |
| Chat errors / empty | `agy` missing or not signed in | Install Antigravity CLI, run `agy login` |
| Timeout mid-turn | Slow model / hung oneshot | Raise `MINA_AGY_TIMEOUT_MS`; check `mina logs -f` |
| Port in use | Stale process | `mina stop`; `scripts/run.sh` frees ports; or `fuser -k 5100/tcp 2050/tcp` |
| UI stale after code change | Production serves last `npm run build` | `mina rebuild` or `mina restart` |
| Empty memory / embed errors | Ollama down / wrong model | Start Ollama, pull `embeddinggemma:latest` |
| Chemistry death spiral | Old state / bad params | `mina reset`; inspect `src/sim/params.py` EVENT_GAIN / sleep thresholds |
| Ephemeral conversations accumulating | Cleanup skipped/failed | Check `agy conversations list`; run `agy conversations clean` |

---

## 12. Tests

```bash
cd /path/to/mina
uv run pytest
# Integration / live LLM tests may be marked; avoid unless requested
```

Primary unit coverage covers sim dynamics, interoception, consolidation, MCP tools, and the `agy` client; full turn pipeline tests need live `agy` auth.

---

## 13. Agent checklist (first session on a machine)

```text
[ ] Python 3.13+, uv, Node 20+, agy CLI present
[ ] uv sync
[ ] agy login
[ ] config.json with username
[ ] Optional: .env, CUSTOMIZATION.md, Ollama
[ ] ./scripts/install.sh  OR  main.py + npm run dev
[ ] health + UI + one chat turn
[ ] After UI edits: mina rebuild and report build id to user
[ ] Do not add Nori; do not route turns through API keys in child env
[ ] Do not commit run/, memory/rag, .env, CUSTOMIZATION.md
```

For product purpose and module map, see **`README.md`**.  
For design non-negotiables (state-blind encoder, Class 1–3 routing, pillar order, FREETIME), see **`docs/architecture.md`**.
