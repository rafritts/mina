'use client'

import { useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { useStatePoller } from '../../lib/hooks/useStatePoller'
import { apiFetch } from '../../lib/api'
import { StatBar } from '../../components/metrics/StatBar'
import { Chip } from '../../components/Chip'
import { StateNotice, offlineDetail } from '../../components/StateNotice'
import { CHEM_EDITOR_GROUPS } from '../../lib/chem-groups'
import { DISPLAY_RANGES } from '../../lib/labels'
import type { ChemicalEntry, SecretionQueueEntry } from '../../lib/api'

export default function NeuroPage() {
  const { state, error } = useStatePoller()
  const [pending, setPending] = useState<Record<string, number>>({})
  const [saving, setSaving] = useState<Record<string, boolean>>({})
  const [resetting, setResetting] = useState(false)
  const [toast, setToast] = useState<{ text: string; ok: boolean } | null>(null)

  const showToast = (text: string, ok: boolean) => {
    setToast({ text, ok })
    window.setTimeout(() => setToast(null), 2600)
  }

  if (!state) {
    return (
      <div className="page page-state">
        <StateNotice
          tone={error ? 'error' : 'loading'}
          title={error ? 'Can’t reach the sim' : 'Connecting'}
          detail={offlineDetail(
            error,
            'Chemistry editors appear once tonic state is available.',
          )}
        />
      </div>
    )
  }

  const resetAllChemistry = async () => {
    if (
      !confirm(
        'Reset all Core 10 chemistry, phasic spikes, upstream drives, receptors, and mood carryover back to clean Big-5 baseline? Keeps chat & memory.',
      )
    ) {
      return
    }
    setResetting(true)
    try {
      await apiFetch('/api/state/reset', { method: 'POST' })
      setPending({})
      showToast('Chemistry reset to clean baseline', true)
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Reset failed', false)
    } finally {
      setResetting(false)
    }
  }

  const save = async (field: string) => {
    setSaving((s) => ({ ...s, [field]: true }))
    try {
      await apiFetch('/api/state', {
        method: 'PATCH',
        body: JSON.stringify({ [field]: pending[field] }),
      })
      setPending((p) => {
        const n = { ...p }
        delete n[field]
        return n
      })
    } finally {
      setSaving((s) => ({ ...s, [field]: false }))
    }
  }

  const cancel = (field: string) => {
    setPending((p) => {
      const n = { ...p }
      delete n[field]
      return n
    })
  }

  return (
    <div className="page page-wide">
      <div className="page-head">
        <div>
          <h1 className="page-title">Chemistry</h1>
          <p className="page-desc">
            Core 10 tonic editors on the unified 0–10 scale. The subtle vertical marker shows each
            chemical’s circadian setpoint.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-danger btn-sm shrink-0"
          onClick={() => void resetAllChemistry()}
          disabled={resetting}
        >
          <RotateCcw className="h-3.5 w-3.5" aria-hidden />
          {resetting ? 'Resetting…' : 'Reset all chemistry'}
        </button>
      </div>

      <div className="grid gap-5 lg:grid-cols-2 mb-6">
        {CHEM_EDITOR_GROUPS.map(({ label, chemicals }) => (
          <section key={label} className="space-y-2.5">
            <div className="label px-0.5">{label}</div>
            <div className="surface-raised divide-y divide-[var(--border-subtle)] overflow-hidden">
              {chemicals.map((field) => {
                const range = DISPLAY_RANGES[field]
                const live = state.chemicals[field]
                const entry: ChemicalEntry | null =
                  live ??
                  (range
                    ? {
                        value: range.min,
                        unit: range.unit,
                        label: '',
                        normalized: 0,
                        norm_max: range.max,
                      }
                    : null)
                if (!entry) return null
                const isDirty = field in pending
                const min = range?.min ?? 0
                const max = entry.norm_max ?? range?.max ?? Math.max(entry.value * 3, 1)
                const step = max <= 1 ? 0.01 : max <= 10 ? 0.1 : 1
                return (
                  <div key={field} className="px-4 py-3.5 space-y-2.5">
                    <StatBar
                      field={field}
                      entry={isDirty ? { ...entry, value: pending[field] } : entry}
                    />
                    <div className="flex items-center gap-2.5">
                      <input
                        type="range"
                        min={min}
                        max={max}
                        step={step}
                        value={pending[field] ?? entry.value}
                        onChange={(e) =>
                          setPending((p) => ({ ...p, [field]: parseFloat(e.target.value) }))
                        }
                        className="flex-1"
                        aria-label={`Adjust ${field.replace(/_/g, ' ')}`}
                      />
                      {isDirty && (
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => void save(field)}
                            disabled={saving[field]}
                          >
                            {saving[field] ? '…' : 'Apply'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm px-1.5"
                            onClick={() => cancel(field)}
                            title="Revert slider"
                            aria-label="Revert slider"
                          >
                            <RotateCcw className="h-3.5 w-3.5" aria-hidden />
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        ))}
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="section">
          <div className="label section-head">Secretion queue · phasic & upstream drives</div>
          {!state.secretion_queue?.length ? (
            <StateNotice
              compact
              title="Queue is quiet"
              detail="Decaying phasic spikes, dips, and Class 2/3 neural drives appear here while active."
            />
          ) : (
            <div className="surface overflow-hidden">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)]">
                    <th className="text-left px-4 py-2.5 text-muted font-medium">Signal</th>
                    <th className="text-right px-4 py-2.5 text-muted font-medium mono">Remaining</th>
                    <th className="text-right px-4 py-2.5 text-muted font-medium mono">Decay/hr</th>
                  </tr>
                </thead>
                <tbody>
                  {state.secretion_queue.map((entry: SecretionQueueEntry, i: number) => {
                    const isDrive = entry.chemical.startsWith('drive:')
                    const cleanName = entry.chemical.replace(/^drive:/, '').replace(/_/g, ' ')
                    return (
                      <tr key={i} className="border-t border-[var(--border-subtle)]">
                        <td className="px-4 py-2 text-secondary">
                          <span className="inline-flex items-center gap-2">
                            <Chip tone={isDrive ? 'info' : entry.remaining >= 0 ? 'success' : 'error'}>
                              {isDrive ? 'drive' : 'phasic'}
                            </Chip>
                            <span className="capitalize">{cleanName}</span>
                          </span>
                        </td>
                        <td className="px-4 py-2 text-right mono">
                          {entry.remaining > 0 ? '+' : ''}
                          {entry.remaining.toFixed(2)}
                        </td>
                        <td className="px-4 py-2 text-right mono text-muted">
                          {entry.rate_per_sim_hour.toFixed(1)}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="section">
          <div className="label section-head">Receptor sensitivities</div>
          <div className="surface overflow-hidden">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-[var(--border-subtle)]">
                  <th className="text-left px-4 py-2.5 text-muted font-medium">Receptor</th>
                  <th className="text-right px-4 py-2.5 text-muted font-medium mono">Sensitivity</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(state.receptor_sensitivity).map(([k, v]) => (
                  <tr key={k} className="border-t border-[var(--border-subtle)]">
                    <td className="px-4 py-2 text-secondary capitalize">{k.replace(/_/g, ' ')}</td>
                    <td className="px-4 py-2 text-right mono">{v.toFixed(2)}×</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
      {toast ? (
        <div className={`toast ${toast.ok ? 'toast-ok' : 'toast-err'}`}>{toast.text}</div>
      ) : null}
    </div>
  )
}
