'use client'

import { useEffect, useState } from 'react'
import { StateNotice } from '../../components/StateNotice'
import { apiFetch, type TokenStats } from '../../lib/api'
import { BUILD_INFO } from '../../lib/build-info'

interface BillingData {
  cap: number
  used: number
  remaining: number
  period?: string
}

interface HeartbeatStatus {
  last_run?: number
  is_running?: boolean
  running?: boolean
}

export default function SystemPage() {
  const [billing, setBilling] = useState<BillingData | null>(null)
  const [tokens, setTokens] = useState<TokenStats | null>(null)
  const [heartbeatStatus, setHeartbeatStatus] = useState<HeartbeatStatus | null>(null)

  useEffect(() => {
    apiFetch<BillingData>('/api/billing').then(setBilling).catch(() => {})
    apiFetch<TokenStats>('/api/tokens').then(setTokens).catch(() => {})
    apiFetch<HeartbeatStatus>('/api/heartbeat/status').then(setHeartbeatStatus).catch(() => {})
  }, [])

  const billingPct =
    billing && billing.cap > 0 ? Math.min(100, (billing.used / billing.cap) * 100) : 0

  return (
    <div className="page">
      <h1 className="page-title">System</h1>
      <p className="page-desc">
        Runtime identity, token telemetry across all 5 pillars, and background heartbeat status.
      </p>

      <div className="grid gap-4 sm:grid-cols-2 mb-6">
        <section className="space-y-2">
          <div className="label">Build & Transport</div>
          <div className="surface-raised p-4 space-y-2 text-xs">
            <div className="flex justify-between gap-3">
              <span className="text-muted">LLM Transport</span>
              <span className="mono text-accent">agy · Gemini Helium</span>
            </div>
            <div className="flex justify-between gap-3">
              <span className="text-muted">Build id</span>
              <span className="mono text-secondary">{BUILD_INFO.id}</span>
            </div>
            <div className="flex justify-between gap-3">
              <span className="text-muted">Git</span>
              <span className="mono text-secondary">{BUILD_INFO.git}</span>
            </div>
            <div className="flex justify-between gap-3">
              <span className="text-muted">Built at</span>
              <span className="mono text-secondary">{BUILD_INFO.builtAt}</span>
            </div>
          </div>
        </section>

        <section className="space-y-2">
          <div className="label">Heartbeat & Billing</div>
          <div className="surface-raised p-4 space-y-3 text-xs">
            {heartbeatStatus && (
              <div className="space-y-1.5">
                <div className="flex justify-between">
                  <span className="text-muted">Freetime last run</span>
                  <span className="mono text-secondary">
                    {heartbeatStatus.last_run
                      ? new Date(heartbeatStatus.last_run * 1000).toLocaleString()
                      : 'never'}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted">Freetime running</span>
                  <span className="mono text-secondary">
                    {heartbeatStatus.is_running || heartbeatStatus.running ? 'yes' : 'no'}
                  </span>
                </div>
              </div>
            )}

            {billing ? (
              <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                <div className="flex justify-between">
                  <span className="text-muted">API spend cap</span>
                  <span className="mono">
                    ${billing.used.toFixed(2)} / ${billing.cap.toFixed(2)}
                  </span>
                </div>
                <div className="metric-track" style={{ height: 5 }}>
                  <div
                    className="metric-fill"
                    style={{
                      width: `${billingPct}%`,
                      background:
                        billingPct > 80
                          ? 'var(--danger)'
                          : billingPct > 60
                            ? 'var(--warning)'
                            : 'var(--success)',
                    }}
                  />
                </div>
                <div className="flex justify-between text-[11px]">
                  <span className="text-faint">{billingPct.toFixed(1)}% used</span>
                  <span className="mono text-muted">${billing.remaining.toFixed(2)} left</span>
                </div>
              </div>
            ) : (
              !heartbeatStatus && (
                <StateNotice
                  bare
                  compact
                  title="No runtime telemetry"
                  detail="Connect to the backend to see heartbeat and billing status."
                />
              )
            )}
          </div>
        </section>
      </div>

      {tokens && (
        <section className="section">
          <div className="label section-head">Token Usage (Session)</div>
          <div className="surface-raised overflow-hidden">
            <div className="px-4 py-3.5 grid grid-cols-2 sm:grid-cols-5 gap-4 border-b border-[var(--border-subtle)]">
              {[
                ['Input', tokens.total_input.toLocaleString()],
                ['Output', tokens.total_output.toLocaleString()],
                ['Reasoning', (tokens.total_reasoning ?? 0).toLocaleString()],
                ['Cached', tokens.total_cached.toLocaleString()],
                ['Turns', tokens.turns.toLocaleString()],
              ].map(([label, val]) => (
                <div key={label} className="space-y-1">
                  <div className="label">{label}</div>
                  <div className="text-base mono text-[var(--text)]">{val}</div>
                </div>
              ))}
            </div>
            {Object.keys(tokens.by_label).length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-[var(--border-subtle)]">
                      <th className="text-left px-4 py-2.5 text-muted font-medium">Pillar / Call</th>
                      <th className="text-right px-4 py-2.5 text-muted font-medium mono">Input</th>
                      <th className="text-right px-4 py-2.5 text-muted font-medium mono">Output</th>
                      <th className="text-right px-4 py-2.5 text-muted font-medium mono">Thinking</th>
                      <th className="text-right px-4 py-2.5 text-muted font-medium mono">Cached</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(tokens.by_label).map(([label, call]) => (
                      <tr key={label} className="border-t border-[var(--border-subtle)]">
                        <td className="px-4 py-2 text-secondary">{label}</td>
                        <td className="px-4 py-2 text-right mono text-muted">
                          {call.input.toLocaleString()}
                        </td>
                        <td className="px-4 py-2 text-right mono text-muted">
                          {call.output.toLocaleString()}
                        </td>
                        <td className="px-4 py-2 text-right mono text-accent">
                          {(call.reasoning ?? 0).toLocaleString()}
                        </td>
                        <td className="px-4 py-2 text-right mono text-muted">
                          {(call.cached ?? 0).toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  )
}
