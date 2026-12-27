'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { ArrowUpRight } from 'lucide-react'
import type { StateData } from '../../lib/api'
import { SECOND_ORDER, THIRD_ORDER, presenceLabel } from '../../lib/presence'
import { Chip } from '../Chip'
import { FeltMetricList } from '../presence/FeltMetricList'
import { FreetimePeek } from '../presence/FreetimePeek'
import { SleepStatusCard } from '../presence/SleepStatusCard'
import { StateNotice, offlineDetail } from '../StateNotice'
import { Sheet } from './Sheet'

function UpdatedAgo({ at }: { at: number | null }) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => {
    const tick = () => setNow(Date.now())
    const start = window.setTimeout(tick, 0)
    const id = window.setInterval(tick, 1000)
    return () => {
      window.clearTimeout(start)
      window.clearInterval(id)
    }
  }, [])
  if (at == null || now == null) return <span>—</span>
  const age = Math.max(0, Math.round((now - at) / 1000))
  return <span>updated {age}s ago</span>
}

export function PresenceSheet({
  open,
  onClose,
  state,
  error,
  lastUpdate,
}: {
  open: boolean
  onClose: () => void
  state: StateData | null
  error: string | null
  lastUpdate: number | null
}) {
  const body = state?.body_state
  const activeAxes = Object.entries(body?.axes ?? {}).filter(
    ([, a]) => a && (a.intensity > 0 || (a.cue && a.cue.trim().length > 0)),
  )

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={state ? `Presence · ${presenceLabel(state)}` : 'Presence'}
      footer={<UpdatedAgo at={lastUpdate} />}
    >
      <div className="p-4 space-y-5">
        {!state ? (
          <StateNotice
            tone={error ? 'error' : 'loading'}
            title={error ? 'Can’t reach the sim' : 'Waiting for the sim'}
            detail={offlineDetail(
              error,
              'Start the backend with uv run python main.py. Presence fills in once state is polling.',
            )}
          />
        ) : (
          <>
            {body && (
              <section>
                <div className="flex items-center justify-between section-head">
                  <div className="label m-0">Body Weather</div>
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
                </div>
                <div className="surface p-3 space-y-1.5 text-[12px]">
                  {activeAxes.length > 0 ? (
                    activeAxes.map(([k, axis]) => (
                      <div key={k} className="leading-snug">
                        <span className="mono text-[9.5px] uppercase tracking-wider text-accent mr-1.5">
                          {axis.state.replace(/_/g, ' ')}
                        </span>
                        <span className="text-secondary">{axis.cue}</span>
                      </div>
                    ))
                  ) : (
                    <p className="m-0 text-muted">Calm-alert personal baseline.</p>
                  )}
                </div>
              </section>
            )}

            <section>
              <div className="label section-head">Sleep</div>
              <SleepStatusCard state={state} density="compact" />
            </section>

            <section>
              <div className="label section-head">Felt state</div>
              <FeltMetricList
                fields={SECOND_ORDER}
                values={state.second_order}
                variant="bar"
                emptyValue={50}
              />
            </section>

            <section>
              <div className="label section-head">Signals</div>
              <FeltMetricList
                fields={THIRD_ORDER}
                values={state.third_order}
                variant="bar"
                emptyValue={0}
              />
            </section>
          </>
        )}

        <FreetimePeek onNavigate={onClose} />

        <nav className="flex flex-wrap gap-x-4 gap-y-1 pt-1 border-t border-[var(--border-subtle)]" aria-label="Presence links">
          <Link
            href="/admin"
            className="inline-flex items-center gap-1 text-[12px] text-muted no-underline hover:text-[var(--text)]"
            onClick={onClose}
          >
            Overview
            <ArrowUpRight className="h-3 w-3" aria-hidden />
          </Link>
          <Link
            href="/admin/neuro"
            className="inline-flex items-center gap-1 text-[12px] text-muted no-underline hover:text-[var(--text)]"
            onClick={onClose}
          >
            Edit Chemistry
            <ArrowUpRight className="h-3 w-3" aria-hidden />
          </Link>
        </nav>
      </div>
    </Sheet>
  )
}
