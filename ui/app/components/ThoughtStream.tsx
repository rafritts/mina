'use client'

import { useEffect, useId, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import {
  Activity,
  BookOpen,
  Brain,
  Check,
  ChevronDown,
  Compass,
  Eye,
  Heart,
  MessageCircle,
  Sparkles,
} from 'lucide-react'
import type { TurnMind, PillarStageId } from '../lib/stream'
import type { BodyStateAxis } from '../lib/api'
import { cn } from '@/lib/utils'
import { Chip } from './Chip'

const STAGES: {
  id: PillarStageId
  label: string
  verb: string
  icon: React.ComponentType<{ className?: string }>
}[] = [
  { id: 'sense', label: 'Sense', verb: 'Reading stimulus', icon: Eye },
  { id: 'chemistry', label: 'Body', verb: 'Chemistry settling', icon: Activity },
  { id: 'feel', label: 'Feel', verb: 'Constructing affect', icon: Heart },
  { id: 'remember', label: 'Recall', verb: 'Surfacing memory', icon: BookOpen },
  { id: 'situate', label: 'Situate', verb: 'Reading the room', icon: Compass },
  { id: 'decide', label: 'Decide', verb: 'Forming intent', icon: Brain },
  { id: 'speak', label: 'Voice', verb: 'Shaping words', icon: MessageCircle },
]

const STAGE_ORDER = STAGES.map((s) => s.id)

function stageIndex(id: PillarStageId | null): number {
  if (!id) return -1
  return STAGE_ORDER.indexOf(id)
}

function formatSec(ms: number | null): string | null {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return null
  const s = ms / 1000
  if (s < 0.05) return null
  if (s < 10) return `${s.toFixed(1)}s`
  return `${Math.round(s)}s`
}

function stageDurationMs(mind: TurnMind, id: PillarStageId): number | null {
  const times = mind.stageTimes
  if (!times || times[id] == null) return null
  const idx = STAGE_ORDER.indexOf(id)
  const start = times[id]
  for (let i = idx + 1; i < STAGE_ORDER.length; i++) {
    const next = times[STAGE_ORDER[i]]
    if (next != null && next >= start) {
      return next - start
    }
  }
  if (mind.completed && mind.completedAt != null && mind.completedAt >= start) {
    return mind.completedAt - start
  }
  return null
}

function totalDurationLabel(mind: TurnMind): string | null {
  if (mind.startedAt != null && mind.completedAt != null && mind.completedAt >= mind.startedAt) {
    return formatSec(mind.completedAt - mind.startedAt)
  }
  return null
}

/** One-line preview for collapsed headers. */
export function mindSummary(mind: TurnMind): string {
  const parts: string[] = []
  if (mind.emotion?.dominant_affect) parts.push(mind.emotion.dominant_affect)
  if (mind.reasoning?.approach) parts.push(mind.reasoning.approach)
  if (mind.reasoning?.tone) parts.push(mind.reasoning.tone)
  if (!parts.length && mind.reasoning?.internal_reaction) {
    const t = mind.reasoning.internal_reaction.trim()
    parts.push(t.length > 52 ? `${t.slice(0, 52)}…` : t)
  }
  if (!parts.length && mind.stageLabel) parts.push(mind.stageLabel)
  return parts.join(' · ') || 'Mind'
}

function LiveStopwatch({ startedAt }: { startedAt: number | null | undefined }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 100)
    return () => window.clearInterval(id)
  }, [])
  const base = startedAt ?? now
  const sec = Math.max(0, (now - base) / 1000)
  return <span className="mono text-[11px] text-accent">{sec.toFixed(1)}s</span>
}

function Typewriter({
  text,
  speed = 72,
  enabled,
}: {
  text: string
  speed?: number
  enabled: boolean
}) {
  const [typed, setTyped] = useState<{ src: string; count: number }>(() => ({
    src: text,
    count: enabled ? 0 : text.length,
  }))

  useEffect(() => {
    if (!enabled || !text) return
    let i = 0
    const step = text.length > 180 ? 2 : 1
    const iv = window.setInterval(() => {
      i += step
      const clamped = Math.min(i, text.length)
      setTyped({ src: text, count: clamped })
      if (clamped >= text.length) window.clearInterval(iv)
    }, 1000 / speed)
    return () => window.clearInterval(iv)
  }, [text, speed, enabled])

  if (!enabled) return <>{text}</>
  const count = typed.src === text ? typed.count : 0

  return (
    <>
      {text.slice(0, count)}
      {count < text.length && (
        <span
          className="inline-block w-[2px] h-[0.95em] ml-0.5 align-middle rounded-full opacity-75"
          style={{ background: 'var(--accent-bright)' }}
        />
      )}
    </>
  )
}

function asNumber(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) {
    return Number(v)
  }
  return null
}

const AXIS_ORDER = [
  'salience',
  'reward',
  'bonding',
  'romance',
  'novelty',
  'arousal',
  'threat',
  'social_threat',
  'aversion',
  'loss',
  'shame',
] as const

const AXIS_NOISE_FLOOR = 2

function encoderReadout(payload: TurnMind['encoder']) {
  if (!payload?.axes) {
    return {
      axes: [] as { key: string; label: string; value: number }[],
      deltas: [] as { chem: string; value: number }[],
      flags: [] as string[],
      quiet: true,
    }
  }
  const rawAxes = payload.axes
  const axes: { key: string; label: string; value: number }[] = []
  const flags: string[] = []
  let maxAxis = 0

  for (const key of AXIS_ORDER) {
    const n = asNumber(rawAxes[key])
    if (n === null) continue
    maxAxis = Math.max(maxAxis, n)
    if (key === 'salience' || n > 0) {
      axes.push({ key, label: key.replace(/_/g, ' '), value: n })
    }
  }

  if (rawAxes.directed_at_mina === true) flags.push('directed at Mina')
  if (rawAxes.register_shift === true) {
    const mag = asNumber(rawAxes.expected_magnitude)
    flags.push(mag !== null && mag > 0 ? `register shift · ${mag}` : 'register shift')
  }
  if (typeof rawAxes.channel === 'string' && rawAxes.channel && rawAxes.channel !== 'dialogue') {
    flags.push(String(rawAxes.channel))
  }
  if (typeof payload.relationship_modifier === 'number') {
    flags.push(`rel ×${payload.relationship_modifier.toFixed(2)}`)
  }

  const deltas = Object.entries(payload.deltas ?? {})
    .map(([chem, v]) => ({ chem, value: asNumber(v) }))
    .filter((d): d is { chem: string; value: number } => d.value !== null && Math.abs(d.value) >= 0.005)
    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value))

  const quiet = maxAxis <= AXIS_NOISE_FLOOR && deltas.length === 0
  return { axes, deltas, flags, quiet }
}

type CardTone = 'sense' | 'chemistry' | 'feel' | 'memory' | 'situate' | 'decide' | 'speak'

function StageCard({
  title,
  badge,
  tone,
  duration,
  live,
  children,
}: {
  title: string
  badge?: string | null
  tone: CardTone
  duration?: string | null
  live: boolean
  children: React.ReactNode
}) {
  return (
    <motion.div
      initial={live ? { opacity: 0, y: 8 } : false}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
      className="mind-card"
      data-tone={tone}
    >
      <div className="flex items-center justify-between gap-2 mb-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="label text-[10px]">{title}</span>
          {badge && <Chip>{badge}</Chip>}
        </div>
        {duration && <span className="mono text-[10px] text-faint shrink-0">{duration}</span>}
      </div>
      <div className="text-[13px] leading-relaxed text-secondary">{children}</div>
    </motion.div>
  )
}

function MiniGauge({
  label,
  value,
  color,
}: {
  label: string
  value: number
  color: string
}) {
  const clamped = Math.min(100, Math.max(0, Math.round(value)))
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[10.5px]">
        <span className="text-muted">{label}</span>
        <span className="mono text-secondary">{clamped}</span>
      </div>
      <div className="metric-track" style={{ height: 3.5 }}>
        <div
          className="metric-fill"
          style={{ width: `${clamped}%`, background: color }}
        />
      </div>
    </div>
  )
}

function activeBodyAxes(body: TurnMind['body']): { key: string; axis: BodyStateAxis }[] {
  if (!body?.axes) return []
  return Object.entries(body.axes)
    .filter(([, a]) => a && (a.intensity > 0 || (a.cue && a.cue.trim().length > 0)))
    .map(([key, axis]) => ({ key, axis }))
}

function MindBody({ mind, live }: { mind: TurnMind; live: boolean }) {
  const currentIdx = stageIndex(mind.stage)
  const done = mind.completed
  const chem = encoderReadout(mind.encoder)
  const bodyAxes = activeBodyAxes(mind.body)
  const activeStageMeta = STAGES.find((s) => s.id === mind.stage)

  return (
    <>
      {/* 7-step Cognitive Spine */}
      <div className="mind-spine">
        {STAGES.map((s, i) => {
          const reached = i <= currentIdx || done
          const passed = i < currentIdx || done
          const active = s.id === mind.stage && !done
          const Icon = s.icon
          const dur = formatSec(stageDurationMs(mind, s.id))
          return (
            <div key={s.id} className="flex items-center gap-1 shrink-0">
              {i > 0 && (
                <div
                  className="w-2.5 h-px transition-colors duration-300"
                  style={{
                    background: reached ? 'var(--accent-border)' : 'var(--border-subtle)',
                  }}
                />
              )}
              <div
                className="mind-stage"
                data-reached={reached ? 'true' : 'false'}
                data-active={active ? 'true' : 'false'}
              >
                {passed && !active ? (
                  <Check className="h-2.5 w-2.5 text-[var(--success)]" aria-hidden />
                ) : (
                  <Icon className="h-2.5 w-2.5" aria-hidden />
                )}
                <span>{s.label}</span>
                {dur && !active && (
                  <span className="mono text-[9.5px] opacity-60">{dur}</span>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {/* Progressive Formulation Cards */}
      <div className="mind-body">
        <AnimatePresence initial={false}>
          {/* 1. Appraisal + Chemistry + Interoceptive Body State */}
          {(mind.encoder || mind.body) && (
            <StageCard
              key="chem-body"
              title="Appraisal & Body Weather"
              badge={mind.body?.posture ? mind.body.posture.replace(/_/g, ' ') : null}
              tone="chemistry"
              duration={formatSec(stageDurationMs(mind, 'sense'))}
              live={live}
            >
              {chem.flags.length > 0 && (
                <div className="flex flex-wrap gap-1.5 mb-2.5">
                  {chem.flags.map((f) => (
                    <Chip key={f}>{f}</Chip>
                  ))}
                </div>
              )}

              {chem.axes.length > 0 && (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-3 gap-y-2 mb-3">
                  {chem.axes.map((a) => (
                    <div key={a.key} className="space-y-1">
                      <div className="flex items-center justify-between text-[10.5px]">
                        <span className="capitalize text-muted">{a.label}</span>
                        <span className="mono text-secondary">{a.value}</span>
                      </div>
                      <div className="metric-track" style={{ height: 3 }}>
                        <div
                          className="metric-fill"
                          style={{
                            width: `${Math.min(100, (a.value / 10) * 100)}%`,
                            background:
                              a.key === 'threat' || a.key === 'social_threat' || a.key === 'loss' || a.key === 'aversion'
                                ? 'var(--danger)'
                                : a.key === 'bonding' || a.key === 'romance'
                                  ? 'var(--tone-feel)'
                                  : 'var(--tone-sense)',
                          }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {chem.deltas.length > 0 ? (
                <div className="flex flex-wrap gap-1.5 mb-2.5">
                  {chem.deltas.map((d) => (
                    <Chip
                      key={d.chem}
                      tone={d.value > 0 ? 'success' : 'error'}
                      className="mono"
                    >
                      {d.value > 0 ? '+' : ''}
                      {d.value.toFixed(2)} {d.chem}
                    </Chip>
                  ))}
                </div>
              ) : mind.encoder ? (
                <p className="m-0 mb-2 text-[12px] text-muted">
                  {chem.quiet
                    ? 'Quiet appraisal — below phasic noise floor.'
                    : 'Registered without a net Class-1 spike.'}
                </p>
              ) : null}

              {/* Interoceptive Body State */}
              {mind.body && (
                <div className="mt-2 pt-2.5 border-t border-[var(--border-subtle)] space-y-1.5">
                  {bodyAxes.length > 0 ? (
                    <div className="space-y-1.5">
                      {bodyAxes.map(({ key, axis }) => (
                        <div key={key} className="flex items-baseline gap-2 text-[12px]">
                          <span className="mono text-[10px] uppercase tracking-wider text-accent shrink-0">
                            {axis.state.replace(/_/g, ' ')}
                          </span>
                          <span className="text-secondary leading-snug">{axis.cue}</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="m-0 text-[12px] text-muted">
                      Body at steady personal baseline — calm-alert and unforced.
                    </p>
                  )}
                  {(mind.body.momentum?.length ?? 0) > 0 && (
                    <p className="m-0 text-[11.5px] text-muted italic">
                      {mind.body.momentum![0]}
                    </p>
                  )}
                </div>
              )}
            </StageCard>
          )}

          {/* 2. Insula — Felt State */}
          {mind.emotion && (
            <StageCard
              key="insula"
              title="Insula · Felt State"
              badge={mind.emotion.availability ? mind.emotion.availability.replace(/_/g, ' ') : null}
              tone="feel"
              duration={formatSec(stageDurationMs(mind, 'feel'))}
              live={live}
            >
              <div className="flex flex-wrap items-baseline justify-between gap-2 mb-2.5">
                <div className="flex flex-wrap items-baseline gap-2">
                  {mind.emotion.dominant_affect && (
                    <span className="serif text-[19px] text-[var(--text)] capitalize leading-none">
                      {mind.emotion.dominant_affect}
                    </span>
                  )}
                  {mind.emotion.trend && (
                    <Chip tone="neutral">{mind.emotion.trend}</Chip>
                  )}
                  {mind.emotion.effort_budget && mind.emotion.effort_budget !== 'normal' && (
                    <Chip tone="warning">effort · {mind.emotion.effort_budget}</Chip>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 mb-3">
                <MiniGauge
                  label="Valence"
                  value={mind.emotion.valence ?? 50}
                  color="var(--tone-feel)"
                />
                <MiniGauge
                  label="Arousal"
                  value={mind.emotion.arousal ?? 50}
                  color="var(--accent)"
                />
              </div>

              {(mind.emotion.emotional_summary ||
                mind.emotion.emotional_response_texturing) && (
                <p className="m-0 mb-1.5 text-[13px] leading-relaxed text-[var(--text-secondary)]">
                  <Typewriter
                    enabled={live}
                    text={
                      mind.emotion.emotional_summary ||
                      mind.emotion.emotional_response_texturing
                    }
                  />
                </p>
              )}

              {mind.emotion.somatic && (
                <p className="m-0 serif italic text-[14px] text-muted leading-snug">
                  <Typewriter enabled={live} text={mind.emotion.somatic} speed={60} />
                </p>
              )}

              {(mind.emotion.dominant_drive || mind.emotion.attention_bias) && (
                <div className="mt-2 pt-2 border-t border-[var(--border-subtle)] flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-muted">
                  {mind.emotion.dominant_drive && (
                    <span>
                      <span className="text-faint">drive · </span>
                      {mind.emotion.dominant_drive}
                    </span>
                  )}
                  {mind.emotion.attention_bias && (
                    <span>
                      <span className="text-faint">attention · </span>
                      {mind.emotion.attention_bias}
                    </span>
                  )}
                </div>
              )}
            </StageCard>
          )}

          {/* 3. Memory + Hippocampus */}
          {(mind.memory.length > 0 || mind.context) && (
            <StageCard
              key="hippocampus"
              title="Memory & Situation"
              badge={
                mind.context?.urgency && mind.context.urgency !== 'none'
                  ? `urgency ${mind.context.urgency}`
                  : null
              }
              tone="situate"
              duration={formatSec(stageDurationMs(mind, 'situate'))}
              live={live}
            >
              {mind.context?.social_context && (
                <div className="mb-2">
                  <Chip tone="info">{mind.context.social_context}</Chip>
                </div>
              )}

              {mind.context?.situational_summary && (
                <p className="m-0 mb-2 whitespace-pre-wrap text-[13px] leading-relaxed">
                  <Typewriter
                    enabled={live}
                    text={mind.context.situational_summary}
                    speed={84}
                  />
                </p>
              )}

              {mind.context?.notable && (
                <div className="rounded-md px-2.5 py-1.5 mb-2.5 text-[12px] text-accent bg-[var(--accent-dim)] border border-[var(--accent-border)]">
                  <span className="mono text-[10px] uppercase tracking-wider mr-1.5 opacity-80">
                    Notable
                  </span>
                  {mind.context.notable}
                </div>
              )}

              {mind.memory.length > 0 && (
                <ul className="m-0 p-0 list-none space-y-1.5 pt-1">
                  {mind.memory.slice(0, 5).map((m, i) => (
                    <li
                      key={i}
                      className="text-[12px] leading-snug pl-2.5 border-l-2"
                      style={{
                        borderColor:
                          m.type === 'kag'
                            ? 'rgba(183,158,245,0.55)'
                            : 'rgba(95,211,160,0.45)',
                      }}
                    >
                      <span className="mono text-[9.5px] uppercase tracking-wider text-faint mr-1.5">
                        {m.type === 'kag' ? 'know' : m.bucket || 'recall'}
                      </span>
                      <span className="text-secondary">{m.text}</span>
                    </li>
                  ))}
                </ul>
              )}
            </StageCard>
          )}

          {/* 4. PFC — Forming Intent & Internal Monologue */}
          {mind.reasoning && (
            <StageCard
              key="pfc"
              title="PFC · Formulating Response"
              tone="decide"
              duration={formatSec(stageDurationMs(mind, 'decide'))}
              live={live}
            >
              {mind.reasoning.internal_reaction && (
                <p className="mind-quote m-0 mb-3">
                  “
                  <Typewriter
                    enabled={live}
                    text={mind.reasoning.internal_reaction}
                    speed={58}
                  />
                  ”
                </p>
              )}

              <div className="flex flex-wrap gap-1.5 mb-2">
                {mind.reasoning.approach && (
                  <Chip tone="warning">{mind.reasoning.approach}</Chip>
                )}
                {mind.reasoning.tone && <Chip>{mind.reasoning.tone}</Chip>}
              </div>

              {mind.reasoning.lead_with && (
                <p className="m-0 text-[12px] text-secondary">
                  <span className="text-faint">lead with · </span>
                  {mind.reasoning.lead_with}
                </p>
              )}
              {mind.reasoning.strategy_rationale && (
                <p className="m-0 mt-1 text-[11.5px] text-muted">
                  {mind.reasoning.strategy_rationale}
                </p>
              )}
            </StageCard>
          )}

          {/* 5. Live Voice Formulation Bridge */}
          {live && !done && (
            <motion.div
              key="live-pulse"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="flex items-center gap-2.5 px-3 py-2 rounded-lg bg-[rgba(223,169,113,0.06)] border border-[rgba(223,169,113,0.16)]"
            >
              <Sparkles className="h-3.5 w-3.5 text-accent animate-pulse shrink-0" aria-hidden />
              <span className="text-[12px] text-secondary">
                {mind.stage === 'speak'
                  ? 'Shaping response in Mina’s voice & updating live scene…'
                  : activeStageMeta
                    ? `${activeStageMeta.verb}…`
                    : `${mind.stageLabel ?? 'Thinking'}…`}
              </span>
            </motion.div>
          )}

          {/* Scene continuity tag when archived */}
          {!live && mind.scene?.scene_time && (
            <div
              key="scene-note"
              className="flex items-center gap-2 px-1 text-[11.5px] text-muted"
            >
              <Compass className="h-3 w-3 text-accent shrink-0" aria-hidden />
              <span className="truncate">
                <span className="text-faint mr-1">Scene ·</span>
                {mind.scene.scene_time}
              </span>
            </div>
          )}
        </AnimatePresence>
      </div>
    </>
  )
}

type Props = {
  mind: TurnMind
  live?: boolean
  collapsible?: boolean
  defaultOpen?: boolean
  className?: string
}

export function ThoughtStream({
  mind,
  live = false,
  collapsible = false,
  defaultOpen = false,
  className,
}: Props) {
  const panelId = useId()
  const [manualToggle, setManualToggle] = useState<{
    defaultBasis: boolean
    value: boolean
  } | null>(null)

  const open = live
    ? true
    : manualToggle && manualToggle.defaultBasis === defaultOpen
      ? manualToggle.value
      : defaultOpen

  if (
    !mind.active &&
    !mind.completed &&
    !mind.stimulus &&
    !mind.encoder &&
    !mind.body &&
    !mind.emotion &&
    !mind.reasoning
  ) {
    return null
  }

  const done = mind.completed
  const head = live
    ? mind.stageLabel ?? 'Formulating'
    : done
      ? mind.skipped
        ? 'Chose silence'
        : 'Formulation'
      : mind.stageLabel ?? 'Mind'

  const summary = mindSummary(mind)
  const duration = totalDurationLabel(mind)
  const chemDeltasCount = Object.values(mind.encoder?.deltas ?? {}).filter(
    (v) => typeof v === 'number' && Math.abs(v) >= 0.005,
  ).length

  if (collapsible && !live) {
    return (
      <div className={cn('mind w-full', className)}>
        <button
          type="button"
          className="mind-head mind-toggle w-full border-0 cursor-pointer text-left"
          style={{ background: 'transparent' }}
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() =>
            setManualToggle({ defaultBasis: defaultOpen, value: !open })
          }
        >
          <div className="flex items-center gap-2.5 min-w-0 flex-1">
            <span className="status-pill h-5 px-2 text-[9.5px] shrink-0" data-tone="live">
              <span className="dot" />
              {mind.skipped ? 'Silence' : 'Mind'}
            </span>
            <span className="text-[12.5px] text-secondary truncate min-w-0">
              {summary}
            </span>
            {chemDeltasCount > 0 && (
              <span className="hidden sm:inline mono text-[10px] text-[var(--success)] shrink-0">
                {chemDeltasCount} Δ
              </span>
            )}
          </div>
          <div className="flex items-center gap-2 shrink-0 ml-2">
            {duration && (
              <span className="mono text-[10.5px] text-faint">{duration}</span>
            )}
            <ChevronDown
              className={cn(
                'h-3.5 w-3.5 text-muted transition-transform duration-200',
                open && 'rotate-180',
              )}
              aria-hidden
            />
          </div>
        </button>

        <AnimatePresence initial={false}>
          {open && (
            <motion.div
              id={panelId}
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="overflow-hidden"
            >
              <MindBody mind={mind} live={false} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    )
  }

  return (
    <div className={cn('w-full', className)}>
      <div className={cn('mind', live && !done && 'mind-live')}>
        {live && !done && <div className="mind-live-bar" />}
        <div className="mind-head">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="status-pill" data-tone={done && !live ? 'live' : 'busy'}>
              <span className={cn('dot', live && !done && 'dot-pulse')} />
              {head}
            </span>
            {mind.emotion?.dominant_affect && (
              <span className="serif italic text-[13.5px] text-secondary truncate">
                {mind.emotion.dominant_affect}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {live && !done ? (
              <LiveStopwatch startedAt={mind.startedAt} />
            ) : duration ? (
              <span className="mono text-[11px] text-muted">{duration}</span>
            ) : null}
          </div>
        </div>
        <MindBody mind={mind} live={live} />
      </div>
    </div>
  )
}
