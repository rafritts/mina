'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import {
  Activity,
  ArrowUpRight,
  Compass,
  FlaskConical,
  GitBranch,
  SlidersHorizontal,
} from 'lucide-react'
import { apiFetch, type SceneResponse, type StateData } from '../lib/api'
import { presenceLabel } from '../lib/presence'
import { CHEM_EDITOR_FIELDS } from '../lib/chem-groups'
import { Chip, chipTone } from './Chip'
import { getChemLabel } from '../lib/labels'

const KEY_FELT = [
  { key: 'mood_valence', label: 'Mood', color: 'var(--accent)' },
  { key: 'energy', label: 'Energy', color: 'var(--success)' },
  { key: 'social_warmth', label: 'Warmth', color: 'var(--tone-feel)' },
  { key: 'cognitive_clarity', label: 'Clarity', color: 'var(--info)' },
] as const

export function LiveContextRail({
  state,
  sceneRevision,
  onOpenScene,
  onOpenTools,
}: {
  state: StateData | null
  sceneRevision: number
  onOpenScene: () => void
  onOpenTools: () => void
}) {
  const [sceneData, setSceneData] = useState<SceneResponse | null>(null)

  useEffect(() => {
    let cancelled = false
    apiFetch<SceneResponse>('/api/scene')
      .then((data) => {
        if (!cancelled) setSceneData(data)
      })
      .catch(() => {
        /* ignore transient */
      })
    return () => {
      cancelled = true
    }
  }, [sceneRevision])

  const body = state?.body_state
  const activeAxes = Object.entries(body?.axes ?? {}).filter(
    ([, a]) => a && (a.intensity > 0 || (a.cue && a.cue.trim().length > 0)),
  )
  const scene = sceneData?.scene
  const hasScene = Boolean(sceneData?.has_content)
  const anxiety = Math.round(state?.third_order?.anxiety ?? 0)

  return (
    <aside className="studio-context-rail" aria-label="Live context">
      <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
        {/* 1. Body Weather & Presence */}
        <section className="surface-raised p-3.5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
              <span className="label">Body Weather</span>
            </div>
            {body?.posture && (
              <Chip
                tone={
                  body.posture === 'intense'
                    ? 'error'
                    : body.posture === 'clear_shift'
                      ? 'warning'
                      : 'neutral'
                }
              >
                {body.posture.replace(/_/g, ' ')}
              </Chip>
            )}
          </div>

          {state ? (
            <>
              <div className="flex items-baseline justify-between gap-2">
                <span className="serif text-[20px] text-[var(--text)] leading-none">
                  {presenceLabel(state)}
                </span>
                <span className="mono text-[10.5px] text-faint">
                  {state.sleeping ? 'sleeping' : 'awake'}
                </span>
              </div>

              {activeAxes.length > 0 ? (
                <div className="space-y-1.5 pt-0.5">
                  {activeAxes.slice(0, 3).map(([k, axis]) => (
                    <div key={k} className="text-[11.5px] leading-snug">
                      <span className="mono text-[9.5px] uppercase tracking-wider text-accent mr-1.5">
                        {axis.state.replace(/_/g, ' ')}
                      </span>
                      <span className="text-muted">{axis.cue}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="m-0 text-[11.5px] text-muted leading-snug">
                  Calm-alert baseline. No acute autonomic spikes or stress drag.
                </p>
              )}

              <div className="grid grid-cols-2 gap-x-3 gap-y-2 pt-2 border-t border-[var(--border-subtle)]">
                {KEY_FELT.map((f) => {
                  const v = Math.round(state.second_order?.[f.key] ?? 50)
                  return (
                    <div key={f.key} className="space-y-1">
                      <div className="flex items-center justify-between text-[10.5px]">
                        <span className="text-muted">{f.label}</span>
                        <span className="mono text-secondary">{v}</span>
                      </div>
                      <div className="metric-track" style={{ height: 3 }}>
                        <div
                          className="metric-fill"
                          style={{ width: `${Math.min(100, Math.max(0, v))}%`, background: f.color }}
                        />
                      </div>
                    </div>
                  )
                })}
              </div>

              {anxiety >= 25 && (
                <div className="flex items-center justify-between text-[11px] pt-1">
                  <span className="text-muted">Anxiety signal</span>
                  <span className="mono text-[var(--danger)]">{anxiety}/100</span>
                </div>
              )}
            </>
          ) : (
            <p className="m-0 text-[12px] text-faint">Waiting for live state…</p>
          )}
        </section>

        {/* 2. Live Scene */}
        <section className="surface p-3.5 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <Compass className="h-3.5 w-3.5 text-[var(--tone-situate)]" aria-hidden />
              <span className="label">Live Scene</span>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm h-6 px-1.5 text-[11px] text-muted"
              onClick={onOpenScene}
            >
              Inspect
              <ArrowUpRight className="h-3 w-3" aria-hidden />
            </button>
          </div>

          {hasScene && scene ? (
            <div className="space-y-2 text-[12px]">
              {scene.scene_time && (
                <p className="m-0 serif text-[14.5px] leading-snug text-[var(--text)]">
                  {scene.scene_time}
                </p>
              )}
              {scene.positions?.length > 0 && (
                <p className="m-0 text-muted leading-snug">
                  {scene.positions.map((p) => `${p.name}: ${p.position}`).join(' · ')}
                </p>
              )}
              {scene.timeline?.length > 0 && (
                <div className="pt-2 border-t border-[var(--border-subtle)] text-[11.5px] text-secondary leading-snug">
                  <span className="mono text-[9.5px] uppercase tracking-wider text-faint block mb-0.5">
                    Latest beat · {scene.timeline[scene.timeline.length - 1].when}
                  </span>
                  {scene.timeline[scene.timeline.length - 1].what}
                </div>
              )}
            </div>
          ) : (
            <p className="m-0 text-[11.5px] text-muted leading-snug">
              Scene continuity updates automatically after Mina replies.
            </p>
          )}
        </section>

        {/* 3. Core 10 Readout (read-only pulse -> links to single Chemistry editor) */}
        {state && (
          <section className="surface p-3.5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <FlaskConical className="h-3.5 w-3.5 text-[var(--tone-chem)]" aria-hidden />
                <span className="label">Core 10 Pulse</span>
              </div>
              <Link
                href="/admin/neuro"
                className="inline-flex items-center gap-0.5 text-[11px] text-muted no-underline hover:text-[var(--text)]"
              >
                Edit
                <ArrowUpRight className="h-3 w-3" aria-hidden />
              </Link>
            </div>

            <div className="grid grid-cols-2 gap-x-3 gap-y-2">
              {CHEM_EDITOR_FIELDS.map((name) => {
                const entry = state.chemicals?.[name]
                if (!entry) return null
                const val = entry.normalized_10 ?? entry.value
                const pct = Math.min(100, Math.max(0, (val / 10) * 100))
                const lbl = getChemLabel(entry)
                const tone = chipTone(lbl?.color)
                return (
                  <div key={name} className="space-y-1">
                    <div className="flex items-center justify-between text-[10.5px]">
                      <span className="capitalize text-muted truncate pr-1">
                        {name.slice(0, 10)}
                      </span>
                      <span className="mono text-secondary">{val.toFixed(1)}</span>
                    </div>
                    <div className="metric-track" style={{ height: 2.5 }}>
                      <div
                        className="metric-fill"
                        data-tone={tone === 'error' ? 'error' : tone === 'warning' ? 'warning' : tone === 'success' ? 'success' : tone === 'info' ? 'info' : 'neutral'}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        )}

        {/* 4. Quick actions */}
        <div className="grid grid-cols-2 gap-2 pt-0.5">
          <button
            type="button"
            className="btn btn-soft btn-sm justify-center"
            onClick={onOpenTools}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden />
            Presets
          </button>
          <Link
            href="/admin/context"
            className="btn btn-soft btn-sm justify-center no-underline"
          >
            <GitBranch className="h-3.5 w-3.5" aria-hidden />
            Trace
          </Link>
        </div>
      </div>
    </aside>
  )
}
