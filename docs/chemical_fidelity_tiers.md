# Chemical Fidelity Ledger — Core 10 & Expansion Gate

**Status:** Active (v2.1 — Core 10 on unified 0–10 physiological scale).

**Design rule:** Start with the major systems that each unlock a clearly distinct behavioral dimension in conversation. Every chemical in the live sim must have:
1. A distinct, biologically grounded upstream pathway (no duplicate drivers).
2. Active dynamics in `src/sim/tick.py` and `src/sim/chemistry.py` (no static scalars).
3. An explicit mapping in `src/sim/interoception.py` (the deterministic body-state compiler).
4. Deterministic scenario tests proving it produces behavior the other variables cannot.

---

## Live Core 10

All 10 live on a unified **0–10 physiological scale** (`0` = absent/depleted, `10` = natural physiological maximum, `>10` reserved for pharmacological states).

| # | Chemical | Class | Timescale | Upstream Pathway | Distinct Behavioral Role |
|---|---|---|---|---|---|
| 1 | **Dopamine** | 1 (Fast NT) | ~60s phasic | `reward`, `novelty`, `romance`, `bonding` (with short-term low-novelty habituation) | **Wanting / curiosity / pull.** Leaning in, asking real questions, restlessness. Distinct from hedonic comfort. |
| 2 | **Serotonin** | 1 (Fast NT) | ~90s phasic + mild diurnal | `reward`, `bonding` vs. `loss`, `social_threat`, `aversion`, `shame` (signed dips!) | **Stability / fuse length.** Grounded patience vs. brittle, thin-skinned reactivity. |
| 3 | **Norepinephrine** | 1 (Fast NT) | ~45s phasic | `arousal`, `threat`, `social_threat`, `novelty`, `loss`, `romance` | **Alertness / cognitive gain (non-valenced).** Sluggish ↔ sharp/focused ↔ wired. |
| 4 | **Epinephrine** | 1 (Spike) | ~2m phasic | Acute `threat` + stake-gated `register_shift` impulse | **Acute heart-drop jolt** on high-stakes relational shifts (*"I love you"*, *"we're done"*). |
| 5 | **Oxytocin** | 2 (Peptide) | ~10m phasic | `social_bonding` drive (`bonding` + `romance`, stake-gated) | **Closeness / trust warmth + anxiolysis** (opposes CRH/cortisol). Never triggered by non-social trivia. |
| 6 | **Endorphins** | 2 (Peptide) | ~15m phasic | `hedonic_comfort` drive (`reward` + `bonding`) minus `social_pain` opioid withdrawal | **Actual comfort / "liking" & social pain buffer.** Dips below baseline on rejection/loss → hollow ache. |
| 7 | **CRH** | 3 (Cascade) | ~10m phasic | `threat_load` drive (`threat`, `social_threat`, `loss`, `shame`, `aversion`) | **Anticipatory unease / dread** in the minutes before cortisol peaks. Never triggered by happy arousal. |
| 8 | **Cortisol** | 3 (Hormone) | ~90m phasic + 8am CAR | Slow HPA rise from sustained `crh` (>2.8) + morning circadian peak | **Sustained stress hangover & emotional inertia.** Lingers long after the acute spike cools. |
| 9 | **Adenosine** | 2 (Homeostat) | ~16h build / ~80m sleep t½ | Waking accumulation; clears during sleep; caffeine relief | **True sleep pressure.** Drives genuine tiredness and triggers auto-sleep (≥8.0) → wake (≤3.0). |
| 10 | **Melatonin** | 3 (Clock) | 2am circadian peak | Wall/virtual clock sine wave | **Circadian night phase.** Soft late-night stillness — explicitly separated from exhaustion. |

---

## Expansion Gate (Deferred Candidates)

Previously, Mina carried 15 additional chemicals that sat mostly inert or duplicated higher-level signals. Each candidate below may be promoted back into `CHEMICAL_PARAMS` **only when** a concrete conversational gap requires it and all four requirements above (pathway, dynamics, interoceptive compiler mapping, scenario test) ship together:

| Candidate | Behavioral Gap That Would Justify Promoting It |
|---|---|
| **Dynorphin** | Modeling a distinct dysphoric crash / emotional flatness specifically *after* intense positive highs (kappa-opioid rebound). |
| **Substance P** | Separating prolonged physical/grief pain amplification from endorphin withdrawal + CRH. |
| **Vasopressin** | Modeling person-specific pair-bond protectiveness / jealousy distinct from general oxytocin warmth. |
| **Ghrelin** | Modeling real time-since-meal hunger ramps that proactively drive `eat` in FREETIME and mild hangriness. |
| **Prolactin** | Modeling a post-peak satisfied refractory period that temporarily damps DA/oxytocin. |
| **Estradiol / Progesterone** | Modeling a multi-week (~28-day) sensitivity/mood modulation wave over long-running deployments. |
| **Testosterone** | Modeling assertiveness / competitive sparring shifts independent of agreeableness + NE. |
| **BDNF** | Modeling multi-day resilience/recovery-speed changes after prolonged stress or sustained positive streaks. |
| **Anandamide** | Modeling distinct endocannabinoid exercise/creative afterglow separate from endorphins. |
| **NPY** | Modeling a dedicated stress-resilience buffer that builds under repeated stress exposure. |
| **Orexin** | Modeling wake-gating / narcolepsy-like transitions beyond adenosine + NE + melatonin. |
| **Glutamate / GABA / ACh** | Scaffold transmitters — only promote if substance pharmacology (e.g. benzos/alcohol kinetics) or explicit encoding/retrieval mode switching becomes a real feature. |
