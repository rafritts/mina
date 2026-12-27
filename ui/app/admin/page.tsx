'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { Activity, ArrowUpRight, FlaskConical } from 'lucide-react'
import { useStatePoller } from '../lib/hooks/useStatePoller'
import { apiFetch, type EventEntry } from '../lib/api'
import { SECOND_ORDER, THIRD_ORDER, presenceLabel } from '../lib/presence'
import { Chip } from '../components/Chip'
import { FeltMetricList } from '../components/presence/FeltMetricList'
import { SleepStatusCard } from '../components/presence/SleepStatusCard'
import { StateNotice, offlineDetail } from '../components/StateNotice'

function formatTs(ts: number): string {
  const diff = Date.now() - ts * 1000
  if (diff < 60_000) return 'just now'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}m ago`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}h ago`
  return new Date(ts * 1000).toLocaleDateString()
}

export default function OverviewPage() {
  const { state, error } = useStatePoller()
  const [events, setEvents] = useState<EventEntry[]>([])

  useEffect(() => {
    apiFetch<EventEntry[]>('/api/events?limit=8')
      .then(setEvents)
      .catch(() => {})
  }, [])

  if (!state) {
    return (
      <div className="page page-state">
        <StateNotice
          tone={error ? 'error' : 'loading'}
          title={error ? 'Can’t reach the sim' : 'Connecting'}
          detail={offlineDetail(
            error,
            'Waiting for chemistry state. Overview fills in as soon as the sim answers.',
          )}
        />
      </div>
    )
  }

  const body = state.body_state
  const activeAxes = Object.entries(body?.axes ?? {}).filter(
    ([, a]) => a && (a.intensity > 0 || (a.cue && a.cue.trim().length > 0)),
  )

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">{presenceLabel(state)}</h1>
          <p className="page-desc">
            Live interoceptive body weather, felt state, signals, and recent events.
          </p>
        </div>
        <Link href="/admin/neuro" className="btn btn-soft btn-sm no-underline">
          <FlaskConical className="h-3.5 w-3.5" aria-hidden />
          Edit chemistry
          <ArrowUpRight className="h-3.5 w-3.5 opacity-70" aria-hidden />
        </Link>
      </div>

      {/* Interoceptive Body Weather */}
      <section className="section">
        <div className="flex items-center justify-between section-head">
          <div className="flex items-center gap-1.5">
            <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
            <div className="label m-0">Interoceptive Body Weather</div>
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
        <div className="surface-raised p-4 space-y-3">
          {activeAxes.length > 0 ? (
            <div className="grid gap-2.5 sm:grid-cols-2">
              {activeAxes.map(([key, axis]) => (
                <div key={key} className="inset space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="label text-[9.5px]">{key.replace(/_/g, ' ')}</span>
                    <Chip
                      tone={
                        axis.intensity >= 3
                          ? 'error'
                          : axis.intensity >= 2
                            ? 'warning'
                            : 'info'
                      }
                    >
                      {axis.state.replace(/_/g, ' ')}
                    </Chip>
                  </div>
                  <p className="m-0 text-[12.5px] text-secondary leading-snug">{axis.cue}</p>
                </div>
              ))}
            </div>
          ) : (
            <p className="m-0 text-[13px] text-secondary leading-relaxed">
              Steady personal baseline — calm-alert, socially open, awake, with no acute spikes or
              background stress pressure.
            </p>
          )}

          {((body?.momentum?.length ?? 0) > 0 || (body?.behavioral_biases?.length ?? 0) > 0) && (
            <div className="pt-2.5 border-t border-[var(--border-subtle)] space-y-1.5 text-[12px] text-muted">
              {(body?.momentum ?? []).map((note, i) => (
                <p key={`m-${i}`} className="m-0 italic text-secondary">
                  {note}
                </p>
              ))}
              {(body?.behavioral_biases ?? []).map((note, i) => (
                <p key={`b-${i}`} className="m-0">
                  {note}
                </p>
              ))}
            </div>
          )}
        </div>
      </section>

      <section className="section">
        <div className="label section-head">Sleep</div>
        <SleepStatusCard state={state} density="page" />
      </section>

      <section className="section">
        <div className="label section-head">Felt state</div>
        <FeltMetricList
          fields={SECOND_ORDER}
          values={state.second_order}
          variant="card"
          emptyValue={50}
        />
      </section>

      <section className="section">
        <div className="label section-head">Signals</div>
        <FeltMetricList
          fields={THIRD_ORDER}
          values={state.third_order}
          variant="card"
          emptyValue={0}
        />
      </section>

      <section className="section">
        <div className="flex items-center justify-between section-head">
          <div className="label m-0">Recent events</div>
          <Link
            href="/admin/events"
            className="text-[12px] text-muted no-underline hover:text-[var(--text)]"
          >
            View all
          </Link>
        </div>
        <div className="surface divide-y divide-[var(--border-subtle)] overflow-hidden">
          {events.length === 0 && (
            <StateNotice
              bare
              compact
              title="No recent events"
              detail="Stimulus, replies, and tool calls land here after a turn."
            />
          )}
          {events.map((ev, i) => (
            <div key={i} className="px-4 py-2.5 flex items-center gap-2.5">
              <Chip tone={ev.type === 'response' ? 'success' : 'neutral'} className="shrink-0">
                {ev.type}
              </Chip>
              <p className="flex-1 min-w-0 text-xs text-secondary truncate m-0">
                {ev.preview ?? ev.result ?? ev.tool ?? '—'}
              </p>
              <span className="mono text-[11px] text-faint shrink-0">
                {formatTs(ev.ts)}
              </span>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
