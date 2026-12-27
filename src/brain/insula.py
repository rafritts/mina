"""
Insula — context-aware felt-state pillar.

Fuses the deterministic Interoceptive Compiler's BodyState brief (body weather)
with the incoming message and immediate exchange (context) to construct how Mina
actually *feels* right now — qualia, somatic texture, and cognitive/effort biases.

Why context-aware (Barrett's constructed emotion):
  Physiological arousal (e.g., racing pulse + high alertness) is ambiguous in
  isolation. Paired with "I love you" it is breathless warmth; paired with
  "we need to talk" it is gut-drop dread.

The Insula never receives raw concentration tables when a compiled BodyState is
provided — all baseline/noise/circadian calibration happens deterministically in
src/sim/interoception.py.
"""
from __future__ import annotations

import json
import re
from typing import Any

from src.application.infra.client import chat_create
from src.application.infra.log import log
from src.config.config import MODEL
from src.sim.decoder import format_decoder_output

_SYSTEM = """\
You are the insula — Mina's interoceptive felt-state translator.

You receive:
  1. A pre-calibrated Body State brief (compiled deterministically from her neurosim).
     Omitted dimensions are at her normal personal baseline — DO NOT invent gloom,
     flatness, anxiety, or fatigue where the brief says baseline.
  2. What just happened (the incoming message and brief recent exchange).
  3. Her Big 5 personality traits and ambient wall clock.

Your job: fuse her body weather with what just happened into how she *feels*
right now — in grounded, lived, non-melodramatic terms (qualia + cognitive biases,
never chemistry jargon or therapy clichés).

## Constructing emotion from body + context

Arousal is ambiguous until paired with the moment:
  - Heart-pounding + warm/open + confession/closeness → breathless, stunned, warm.
  - Heart-pounding + stung/tense + rejection/conflict → gut-drop dread, braced, sharp.
  - Calm-alert baseline + ordinary chat → ordinary, present, unforced (NOT "quietly
    depleted" or "subdued"). Ordinary is allowed to be ordinary.

## Baseline & sleepiness discipline

- When Posture is `baseline`:
  valence 50–58, arousal 45–55, availability open/fully_open,
  dominant_affect calm | steady | present | content | curious (NEVER flat, subdued,
  drowsy, heavy, depleted, empty).
- "Late-night quiet" (circadian melatonin without high sleep pressure) is evening
  stillness, NOT exhaustion. Reserve drowsy/sleepy/heavy lids ONLY for
  `crushing_sleep_pressure` or `sleeping`.
- Prior emotional state is continuity, not destiny: if body posture is baseline now,
  do not drag prior low mood forward.

## Big 5 influence

- High neuroticism (>60): negative shifts hit sharper and feel louder; baseline is
  still ordinary.
- Extraversion colors social warmth when warmth is active.
- Conscientiousness shapes composure vs. leakage.

## Output schema (JSON, nothing else)

{
  "emotional_summary":            "1-3 sentences, second person, present tense, grounded",
  "dominant_affect":              "single word (e.g. calm, steady, curious, warm, breathless, stung, uneasy, guarded, tender)",
  "trend":                        "rising | falling | stable | shifting",
  "emotional_response_texturing": "felt texture and register, 1-2 sentences",
  "arousal":                      0-100,
  "valence":                      0-100,
  "availability":                 "fully_open | open | neutral | guarded | closed",
  "dominant_drive":               "one short concrete phrase (what she wants right now)",
  "somatic":                      "one grounded sentence of bodily feel (no melodrama)",
  "attention_bias":               "one short phrase: what catches her eye first in the message",
  "effort_budget":                "minimal | low | normal | engaged | high",
  "interpretation_bias":          "one short directive for the PFC reasoning pillar"
}

Valence: 0 = severely dysphoric, 50 = ordinary fine baseline, 100 = elated.
Arousal: 0 = shut down, 50 = calm-alert baseline, 100 = intense activation.
"""

_BASELINE_MISREAD_AFFECTS = frozenset({
    "flat", "subdued", "drowsy", "heavy", "depleted", "empty",
    "numb", "lethargic", "tired", "exhausted", "low", "blah",
})

_SLEEPY_AFFECTS = frozenset({
    "drowsy", "sleepy", "tired", "exhausted", "lethargic", "heavy",
    "groggy", "somnolent", "fatigued", "weary",
})


def run_insula(
    decoder_or_body: dict[str, Any],
    big5: dict[str, float],
    prior_emotional_state: dict | None = None,
    *,
    body_state: dict[str, Any] | None = None,
    stimulus: str = "",
    recent_excerpt: str = "",
) -> dict:
    """
    Run the context-aware insula pillar.

    Preferred call: pass `body_state` (compiled by compile_body_state) plus
    `stimulus` and `recent_excerpt`. Falls back gracefully if called with a
    legacy raw decoder dict.
    """
    from src.brain.time_context import format_host_time_line

    # Support either explicit body_state kwarg or passing body_state as first arg.
    compiled = body_state
    if compiled is None and isinstance(decoder_or_body, dict) and "prompt_block" in decoder_or_body:
        compiled = decoder_or_body

    big5_block = _format_big5(big5)
    time_line = format_host_time_line()

    parts = [f"## Wall clock\n{time_line}"]

    if compiled is not None:
        posture = str(compiled.get("posture") or "baseline")
        parts.append(f"## Compiled body state\n{compiled['prompt_block']}")
    else:
        posture = _legacy_posture(decoder_or_body)
        parts.append(f"## Overall posture\n{posture}")
        parts.append(f"## Decoded chemical state\n{format_decoder_output(decoder_or_body)}")

    if recent_excerpt and recent_excerpt.strip():
        parts.append(f"## Immediate exchange\n{recent_excerpt.strip()}")
    if stimulus and stimulus.strip():
        parts.append(f"## What just landed\n{stimulus.strip()}")

    parts.append(big5_block.strip())

    prior_block = _format_prior(prior_emotional_state, posture)
    if prior_block:
        parts.append(prior_block.strip())

    user_prompt = "\n\n".join(parts)

    try:
        resp = chat_create(
            model=MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=0.3,
            response_format={"type": "json_object"},
            call_label="insula",
        )
        raw = resp.choices[0].message.content or ""
        result = _parse(raw)
        result = _enforce_invariants(result, posture=posture, body_state=compiled, legacy_decoder=decoder_or_body)
        log(
            "INSULA",
            f"affect={result.get('dominant_affect', '')} "
            f"valence={result.get('valence', 50)} arousal={result.get('arousal', 50)} "
            f"availability={result.get('availability', '')}"
            f"{' [DEGRADED]' if result.get('degraded') else ''}",
        )
        return result
    except Exception as e:
        log("INSULA/ERR", str(e))
        return _default_output(degraded=True)


def format_emotional_state_block(emotional_state: dict) -> str:
    if not emotional_state:
        return ""
    lines = [
        f"{key}: {val}"
        for key, val in emotional_state.items()
        if key != "degraded"
    ]
    return "[Emotional State]\n" + "\n".join(lines)


def _format_big5(big5: dict[str, float]) -> str:
    parts = [f"{k}={v:.0f}" for k, v in big5.items()]
    return f"## Big 5\n{', '.join(parts)}\n"


def _format_prior(prior: dict | None, posture: str) -> str:
    if not prior:
        return ""
    affect = prior.get("dominant_affect", "")
    trend = prior.get("trend", "")
    if posture == "baseline":
        return (
            f"## Prior emotional state\n"
            f"dominant_affect: {affect}, trend: {trend}\n"
            f"NOTE: body state is at baseline now — do not carry prior low mood/fatigue forward."
        )
    return f"## Prior emotional state\ndominant_affect: {affect}, trend: {trend}"


def _legacy_posture(decoder_output: dict) -> str:
    max_sig = 0
    for vals in (decoder_output or {}).values():
        if isinstance(vals, dict) and "gap" in vals:
            try:
                g = abs(int(vals["gap"]))
            except (TypeError, ValueError):
                continue
            if g >= 2:
                max_sig = max(max_sig, g)
    if max_sig == 0:
        return "baseline"
    if max_sig == 2:
        return "mild_shift"
    if max_sig <= 4:
        return "clear_shift"
    return "intense"


def _ferocious_sleep(body_state: dict | None, legacy_decoder: dict | None) -> bool:
    if body_state is not None:
        return bool(body_state.get("ferocious_sleep_pressure"))
    ade = (legacy_decoder or {}).get("adenosine") or {}
    if isinstance(ade, dict):
        try:
            return int(ade.get("gap", 0)) >= 4 or int(ade.get("normalized", 0)) >= 7
        except (TypeError, ValueError):
            pass
    return False


def _enforce_invariants(
    result: dict,
    *,
    posture: str,
    body_state: dict | None,
    legacy_decoder: dict | None,
) -> dict:
    """Lightweight deterministic safety rails for baseline and non-sleepy nights."""
    out = dict(result)
    affect = str(out.get("dominant_affect", "")).lower().strip()

    if posture == "baseline":
        valence = int(out.get("valence", 50))
        arousal = int(out.get("arousal", 50))
        if affect in _BASELINE_MISREAD_AFFECTS or valence < 48 or arousal < 40:
            log("INSULA", f"baseline guard: was affect={affect} V={valence} A={arousal}")
            if affect in _BASELINE_MISREAD_AFFECTS:
                out["dominant_affect"] = "calm"
            out["valence"] = max(valence, 52)
            out["arousal"] = max(arousal, 50)
            if out.get("availability") in ("neutral", "guarded", "closed", ""):
                out["availability"] = "open"
            summary = str(out.get("emotional_summary", "")).lower()
            if any(w in summary for w in ("flat", "subdued", "drows", "deplet", "empty", "heavy")):
                out["emotional_summary"] = (
                    "You feel ordinary and present — at your usual baseline, neither lifted nor dragged."
                )
                out["somatic"] = "Body is neutral and comfortable — no notable tension or heaviness."
                out["effort_budget"] = "normal"

    if not _ferocious_sleep(body_state, legacy_decoder):
        affect = str(out.get("dominant_affect", "")).lower().strip()
        summary = str(out.get("emotional_summary", "")).lower()
        sleepy_words = (
            "drows", "sleepy", "sleepiness", "need to sleep", "go to bed",
            "falling asleep", "heavy lids", "exhausted", "groggy", "nodding off",
        )
        if affect in _SLEEPY_AFFECTS or any(w in summary for w in sleepy_words):
            log("INSULA", f"sleepiness guard: stripped false sleepiness ({affect})")
            if affect in _SLEEPY_AFFECTS:
                out["dominant_affect"] = "calm"
            out["arousal"] = max(int(out.get("arousal", 50)), 44)
            if out.get("availability") in ("neutral", "guarded", "closed", ""):
                out["availability"] = "open"
            out["emotional_summary"] = (
                "You feel awake enough — present and ordinary, not fighting sleep."
            )
            out["somatic"] = "Body is fine for talking — no crushing heaviness."

    return out


def _parse(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.MULTILINE)
    raw = re.sub(r"\s*```$", "", raw, flags=re.MULTILINE).strip()
    try:
        d = json.loads(raw)
        if not isinstance(d, dict):
            return _default_output(degraded=True)
        effort = str(d.get("effort_budget", "normal")).lower().strip()
        if effort not in ("minimal", "low", "normal", "engaged", "high"):
            effort = "normal"
        return {
            "emotional_summary":            str(d.get("emotional_summary", "")),
            "dominant_affect":              str(d.get("dominant_affect", "calm")),
            "trend":                        str(d.get("trend", "stable")),
            "emotional_response_texturing": str(d.get("emotional_response_texturing", "")),
            "arousal":                      max(0, min(100, int(d.get("arousal", 50)))),
            "valence":                      max(0, min(100, int(d.get("valence", 50)))),
            "availability":                 str(d.get("availability", "open")),
            "dominant_drive":               str(d.get("dominant_drive", "")),
            "somatic":                      str(d.get("somatic", "")),
            "attention_bias":               str(d.get("attention_bias", "")),
            "effort_budget":                effort,
            "interpretation_bias":          str(d.get("interpretation_bias", "")),
        }
    except (json.JSONDecodeError, Exception):
        return _default_output(degraded=True)


def _default_output(*, degraded: bool = False) -> dict:
    out: dict[str, Any] = {
        "emotional_summary": (
            "You feel present and ordinary — at baseline, calmly available, nothing dragging you down."
        ),
        "dominant_affect": "calm",
        "trend": "stable",
        "emotional_response_texturing": "Calm, available, no strong pull in any direction.",
        "arousal": 50,
        "valence": 52,
        "availability": "open",
        "dominant_drive": "mild social presence",
        "somatic": "Relaxed, no tension she can name.",
        "attention_bias": "takes the message at face value",
        "effort_budget": "normal",
        "interpretation_bias": "Read generously; meet them as yourself at rest.",
    }
    if degraded:
        out["degraded"] = True
    return out
