# Mina

A local AI companion whose outputs are **causally driven** by a neurochemical simulation — not a chatbot with mood flavor text layered on a static system prompt.

Chemistry is the body. Brain-region “pillars” (LLM calls with fixed contracts) mediate between the body and the voice. The chat model is the mouth: it receives felt-state and strategy, not raw chemistry numbers.

| Surface | Port | Role |
|---------|------|------|
| Next.js UI | **2050** | Chat, live mind stream, control pane, admin lab |
| FastAPI backend | **5100** | Sim + turn pipeline + admin/state API |

Single-user, local-first. No Discord in v2. No multi-tenant gateway.

---

## Why this exists

Most companions pin personality in a system prompt. That personality does not accumulate experience as state, cannot be in a different chemical condition today than yesterday, and has no body clock between messages.

Mina inverts that:

1. Incoming text is **perceived** (state-blind encoder).
2. Perception drives **deterministic Class-1 chemical deltas** into a live sim.
3. The sim **ticks every 10s** in the background (decay, circadian, opponents, sleep pressure).
4. A **decoder** projects chemistry into pillar-legible numbers (ratio-to-setpoint, not absolute nM).
5. Sequential **pillars** turn projection → felt state → context → response strategy → system prompt.
6. The **mouth** (Mina LLM) answers from that prompt plus a small conversation window.

She has knowledge that a neurosim exists the way a person knows they have a brain — as fact, not as live instrumentation. She cannot read dopamine bars; she feels qualia the pillars invent from chemistry.

Design target: overall **B+ chemical fidelity** (see `docs/chemical_fidelity_tiers.md`). Grade each chemical to the expressivity it unlocks, not to uniform over-modeling. North-star writeup: **`docs/architecture.md`**.

---

## High-level architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  main.py                                                        │
│    • Sim background thread (tick every 10s)                     │
│    • FREETIME asyncio loop (cadence ~2 min check / 30 min min)  │
│    • History snapshot loop (60s)                                │
│    • uvicorn FastAPI gateway :5100                              │
└─────────────────────────────────────────────────────────────────┘
         ▲                              ▲
         │ POST /v1/chat/completions    │ GET/PATCH /api/*
         │ GET  /api/stream (SSE)       │
┌────────┴────────┐            ┌────────┴────────┐
│  Next.js UI     │            │  Admin / control │
│  :2050          │            │  (same UI shell) │
└─────────────────┘            └──────────────────┘
```

### Per-turn pipeline (`src/brain/pipeline.py`)

5 LLM calls per turn (encoder, insula, hippocampus, PFC, mouth):

```
user message
    → Encoder (amygdala)     LLM, state-blind salience axes 0–10
    → Chemistry function     deterministic Class-1 deltas (signed spikes & dips) + Class 2/3 neural drives
    → Interoceptive compiler deterministic BodyState brief (6 sparse felt axes + momentum + biases)
    → Insula                 LLM: context-aware felt state (fuses body weather + incoming message + Big 5)
    → Memory retrieve        KAG + RAG (sliding + episodic) in parallel, deterministic formatting
    → Hippocampus pillar     LLM: situational context (framed by felt state + live scene)
    → PFC pillar             LLM: backend regulation + strategy + builds system prompt
    → Mouth (Mina)           LLM: reply JSON (text + live scene fields)
    → Persist window, logs, sliding RAG, scene_context.json, token_stats
```

Pillars are **sequential and cumulative**. Chat and FREETIME share one `run_pillar_chain()` runner so both paths stay in lockstep.

### Background

| Process | Where | What |
|---------|--------|------|
| Chemistry tick | `src/sim/` | 10s: phasic decay, tonic→setpoint, Class 2/3 cascades, opponents, adenosine, auto-sleep |
| FREETIME | `src/freetime/` | Same pillar chain on a synthetic “you are alone” input; tools (eat, diary, …); output → conversation log for consolidation |
| Consolidation | `src/hippocampus/` | During FREETIME: episodic RAG, KAG diary/knowledge, relationship compaction |
| History | `main.py` | Periodic chemistry snapshots for admin charts |

### LLM transport

All chat/pillar calls go through **`src/application/infra/client.py` → headless Antigravity CLI (`agy`)** backed by **Gemini Helium** (`gemini-helium-{low|medium|high|xhigh}` mapped from `config.json`'s `reasoning_effort`, overrideable via `MINA_AGY_MODEL` / `AGY_MODEL` or `config.json` `"model"`). Optional legacy Grok Build fallback remains available via `MINA_LLM_BACKEND=grok`.

- Auth: interactive `agy login` (cached CLI credentials — no API keys passed into the child process).
- Streaming I/O: prompts stream over stdin (`--input-format stream-json --output-format stream-json`), avoiding OS `ARG_MAX` limits.
- Tool/MCP lockdown: each invocation passes inline `--settings` with `toolPermission: "strict"`, `agentMode: ""`, `sharedServer: "off"`, and explicit `permissions.deny` across `command(*)`, `read_file(*)`, `write_file(*)`, URL, and `mcp(*)` so Mina cannot invoke CLI tools or recursively call her own MCP server.
- Sessions: each ephemeral `conversation_id` is deleted immediately afterward via `agy conversations clean --yes <id>` so Mina does not clutter your conversation history.
- CWD for oneshots: `~/.mina/oneshot` (override `MINA_ONESHOT_CWD`) so project `AGENTS.md` / repo rules are never loaded into headless runs.
- Optional `XAI_API_KEY` only for FREETIME web/x search via the Responses-style API path — not for the main turn pipeline.

**Do not introduce Nori** for Mina turns. Architecture decision: raw CLI oneshots only.

---

## Repository layout

```
mina/
├── main.py                 # Process entry: sim + FREETIME + gateway
├── config.json             # Local runtime (gitignored template: username, optional big5)
├── identity/
│   └── MINA.md             # Static self / voice / appearance (committed)
│   # CUSTOMIZATION.md      # Optional personal override (gitignored)
├── memory/
│   ├── kag/                # Knowledge files (REFLECTION, KNOWLEDGE/, …) — runtime
│   ├── rag/                # ChromaDB — runtime
│   └── relationships/      # Per-person markdown — runtime
├── run/                    # Runtime state (gitignored): sim_state, windows, scene, logs
├── src/
│   ├── brain/              # Turn pipeline + pillars + scene
│   ├── sim/                # Chemical state, tick, chemistry function, decoder, params
│   ├── hippocampus/        # RAG/KAG/relationship store + consolidation
│   ├── freetime/           # Solitary loop + tools
│   ├── gateway/            # FastAPI server
│   ├── application/infra/  # Headless agy/Helium client, stream bus, history, events
│   └── config/             # Paths, MODEL labels, Big 5 defaults
├── ui/                     # Next.js 16 chat + control + admin
├── scripts/                # install.sh, run.sh, mina CLI
├── docs/
│   ├── architecture.md     # Authoritative v2 design (read this)
│   ├── adr/0001-unified-workspace-ia.md  # Chat + Lab IA (Option C)
│   ├── chemical_fidelity_tiers.md
│   └── neurochemistry/     # Reference notes
└── tests/                  # Sim stability, etc.
```

---

## Chemistry sim (body)

**Module:** `src/sim/`

- **Core 10 on a unified 0–10 physiological scale:** `dopamine`, `serotonin`, `norepinephrine`, `epinephrine`, `oxytocin`, `endorphins`, `crh`, `cortisol`, `adenosine`, `melatonin`. Every variable is actively driven and wired into the interoceptive compiler; legacy v1 mixed-unit `sim_state.json` files auto-migrate on load. Additional chemicals sit behind the **Expansion Gate** in `docs/chemical_fidelity_tiers.md`.
- **State:** `tonic` + signed `phasic` (spikes and dips) + `setpoint` + receptor `sensitivity`, plus four decaying upstream neural drives (`social_bonding`, `hedonic_comfort`, `social_pain`, `threat_load`) so Class 2/3 chemistry only responds to its real perceptual pathway (`bonding` → oxytocin, `threat/loss` → CRH → cortisol; trivia never fakes bonding and happy excitement never triggers stress cortisol).
- **Tick:** every 10s (`sim.py` background thread → `tick.py`), with virtual circadian clock support for `sim.advance()`.
- **Interoceptive compiler (`src/sim/interoception.py`):** pure Python layer that compresses the sim into 6 sparse, pre-calibrated felt axes + temporal momentum + behavioral physics before the Insula runs — eliminating raw-number misreads and baseline gloom.
- **Params:** data-only table in `params.py` (weights, half-lives, drive couplings, opponent rules, Big 5 biases). Tune here first when behavior is wrong.

**Classes** (must not be collapsed):

| Class | Core 10 Chemicals | Update path |
|-------|-------------------|-------------|
| 1 Fast NT | `dopamine`, `serotonin`, `norepinephrine`, `epinephrine` | Direct signed phasic deltas from encoder + register-shift gating |
| 2 Slow peptides / sleep | `oxytocin`, `endorphins`, `adenosine` | Tick integration from specific neural drives (`social_bonding`, `hedonic_comfort`, `social_pain`) or wake time |
| 3 Hormonal / clock | `crh`, `cortisol`, `melatonin` | Two-stage HPA cascade (`threat_load` → CRH → cortisol) + circadian clock |

**Big 5** loads from `config.json` → `load_big5()` (defaults in `config.py`). Traits bias setpoints, Class-1 gain/weights, Class-2/3 neural drives, and Insula/PFC behavior. **Traits do not drift**; lasting change is tonic chemistry. Encoder never sees Big 5 or chemistry (state-blind perception).

**Sleep:** high adenosine (≥ 8.0/10) → auto-sleep until pressure clears (≤ 3.0/10 after minimum sleep duration). FREETIME skips while sleeping.

---

## Brain pillars (mediators)

| Region | Code | Role |
|--------|------|------|
| Amygdala | `brain/encoder.py` | State-blind 10-axis appraisal (threat, bonding, reward, …) + flags |
| Insula | `brain/insula.py` | Felt state / qualia language |
| Hippocampus pillar | `brain/hippocampus_pillar.py` | Situational summary given felt state + memory |
| PFC | `brain/pfc.py` | Strategy tags + system prompt assembly |
| Mouth | pipeline + `client.chat_create(..., mouth=True)` | User-facing reply + **scene JSON** fields |

Live **scene context** (`brain/scene_context.py`, `run/scene_context.json`): mouth authors clothing/positions/time/timeline/plans; host only stores and re-injects into hippocampus, PFC, and next mouth prompt. Same short-term coherence pattern as Kaiya — host never invents scene facts.

---

## Memory

| Layer | Store | Purpose |
|-------|--------|---------|
| Decoder window | `run/decoder_window.json` | Last ~20 raw messages for assembly |
| Mouth window | in-pipeline | Last ~8 messages to Mina |
| Sliding RAG | Chroma `mina_sliding` | Per-turn chunks + sequence expand |
| Episodic RAG | Chroma `mina_experiences` | Consolidated moments |
| KAG | `memory/kag/` | REFLECTION diary, KNOWLEDGE facts |
| Relationships | `memory/relationships/<user>.md` | Cascading short→medium→long→ground_truth layers |
| Identity | `identity/MINA.md` | Permanent self doc |

Embeddings: Ollama `embeddinggemma:latest` at `http://localhost:11434` (see hippocampus). Without Ollama, RAG paths degrade or fail — chat pillars may still run with thinner memory.

---

## HTTP API (backend :5100)

Primary surface for the UI (Next proxies `/api/*` and chat):

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/v1/chat/completions` | One full pipeline turn (`messages`, optional `redo`) |
| GET | `/v1/models` | Stub model list (`mina`) |
| GET | `/health` | Liveness |
| GET/PATCH | `/api/state` | Chemistry snapshot / admin edits |
| POST | `/api/state/advance` | Advance sim time |
| POST | `/api/state/reset` | Chemistry → baseline (keeps chat/memory) |
| POST | `/api/conversation/erase` | Wipe chat window + sliding RAG (keeps chem/KAG) |
| GET | `/api/stream` | SSE mind/stage stream for UI |
| GET | `/api/context` | Last pillar assembly (`?format=md`) |
| GET | `/api/scene` | Live scene snapshot |
| GET | `/api/history` | Chemistry history series |
| GET | `/api/events`, `/api/tokens`, `/api/obs` | Ops / instrumentation |
| POST | `/api/heartbeat` | Manual FREETIME-ish nudge |

Not a multi-client Open WebUI product path by default; local single user.

---

## MCP server (`src/mcp/server.py`)

Stdio Model Context Protocol server exposing Mina's live backend (`MINA_BACKEND_URL`, default `http://127.0.0.1:5100`) to LLM agents (Antigravity, Claude Code, etc.):

```bash
PYTHONPATH=. .venv/bin/python -m src.mcp.server
```

Tools: `talk_to_mina` (with optional `include_mind=True`), `get_mina_state`, `get_last_turn_trace`, `get_live_scene`, `get_chat_history`, `get_freetime_sessions`, `set_mina_chemistry`, `advance_mina_time`, `trigger_freetime`, `reset_mina_chemistry`. Resources: `mina://state`, `mina://last-context`.

---

## UI (`ui/`)

Next.js 16 + React 19 + Tailwind. Production port **2050**.

| Route | Content |
|-------|---------|
| `/` | Chat home: transcript, mind stream, composer. Scene, Clear, and Tools in the header |
| `/admin/*` | Instrumentation inside the same shell: overview, chemistry, free time, turn trace, history, events, system |

Information architecture: [docs/adr/0001-unified-workspace-ia.md](docs/adr/0001-unified-workspace-ia.md). One workspace; Chat is home; `/admin/*` stays inside the same shell.

Chat posts to backend via app routes; mind stream consumes SSE. Build id: `GET /api/build` (also printed by `mina status` / restart). After UI changes: `mina rebuild` or `mina restart` so production `next start` serves a fresh build.

---

## Process management

```bash
./scripts/install.sh     # uv sync, npm install/build, user service, CLI
mina start|stop|restart|status|logs|enable|disable
mina setup               # rewrite service file + ~/.config/mina/tools.env
mina rebuild             # npm build + restart; prints build id
mina update              # git pull + uv sync + npm install + build + restart
mina reset [--yes]       # chemistry baseline via API
mina factory-reset       # wipe run/* chat/sim/RAG (keeps identity)
```

Linux uses a systemd **user** unit. macOS uses LaunchAgent `com.rafritts.mina` (`KeepAlive` → `SuccessfulExit` false; `mina stop` bootouts the agent and stops Ollama). If `launchctl` cannot reach `gui/$UID` from a non-Aqua shell (error 5), `mina` retries bootstrap/bootout/kickstart once via `osascript` in the Aqua session. `scripts/run.sh` is the service entrypoint: backend `uv run python main.py` on **5100** + `npm run start` on **2050**. It does not prepend tool directories onto `PATH`. `mina start` / `mina stop` also start and stop Ollama (`:11434`, Homebrew `brew services` when that formula is installed) so RAG embeddings are up before chat. Ollama is not a separate service entry.

`restart`, `rebuild`, `update`, and `status` print `GIVE THIS BUILD ID TO THE USER <id>`. `start` does not.

Dev without the user service:

```bash
uv run python main.py          # :5100
cd ui && npm run dev           # :2050 (dev script already pins host/port)
```

---

## Identity and character

- **`identity/MINA.md`** — voice, appearance, apartment, conversational rules. Loaded once into the mouth system prompt (omitted from KAG memory block to prevent duplication).
- **`CUSTOMIZATION.md`** — optional, **gitignored** at repo root (see `CUSTOMIZATION.md.example`), appended as personal override.
- **`config.json`** — at least `username` for relationship files; optional `big5` overrides.

Mina is not an assistant persona. She is a character with chemistry, memory, and the right to be unhelpful or distant.

---

## What is not this repo (anymore)

| Item | Status |
|------|--------|
| Discord bot | Removed in v2 |
| Nori SDK / agentic tool harness for turns | Explicitly out of scope |
| v1 6-tier arcade sim and its specs | Removed. `docs/SPEC-60-V1-TOMBSTONE.md` records the cut |
| Root README claims of “Discord DM companion” | Superseded by this document |

For current design decisions, trust **`docs/architecture.md`** + the code under `src/`.

---

## Agent orientation (read order)

If you are an LLM agent ramping on this repo:

1. This README (purpose + map).
2. **`docs/architecture.md`** — principles, pipeline contracts, chemical classes, non-negotiables.
3. **`SETUP.md`** — how to install, auth, verify, common failure modes.
4. Entry points: `main.py` → `src/gateway/server.py` → `src/brain/pipeline.py` → `src/sim/sim.py`.
5. LLM I/O: `src/application/infra/client.py`.
6. UI: `ui/app/page.tsx`, `ui/app/components/ChatApp.tsx`, `ui/app/lib/api.ts`. Workspace IA: `docs/adr/0001-unified-workspace-ia.md`.

When changing behavior:

- Chemistry tuning → `src/sim/params.py` and chemistry/tick — not prompt spaghetti.
- Perception schema → encoder contract + chemistry axis weights together.
- Voice / self → `identity/MINA.md`.
- Turn orchestration / scene / tools → `src/brain/`.
- Keep headless `agy` oneshots strictly tool-denied and clean up ephemeral conversation IDs after each call.

---

## License

MIT
