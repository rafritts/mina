'use client'

import { useCallback, useEffect, useState } from 'react'
import {
  BookOpen,
  Database,
  FileText,
  HeartHandshake,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Trash2,
} from 'lucide-react'
import { apiFetch } from '../../lib/api'
import { clearRemoteTranscript } from '../../lib/chat-store-api'
import { Chip } from '../../components/Chip'
import { StateNotice, offlineDetail } from '../../components/StateNotice'

interface MemoryWindowMsg {
  role?: string
  content?: string
  ts?: number
}

interface RagItem {
  id: string
  text: string
  ts: number | null
  meta: Record<string, unknown>
}

interface KagFile {
  name: string
  chars: number
  content: string
}

interface RelationshipItem {
  person: string
  modifier: number
  content: string
}

interface MemoryPayload {
  decoder_window: {
    count: number
    messages: MemoryWindowMsg[]
  }
  rag: {
    episodic_count: number
    episodic: RagItem[]
    sliding_count: number
    sliding: RagItem[]
  }
  kag: {
    count: number
    files: KagFile[]
  }
  relationships: {
    count: number
    current_user: string
    current_modifier: number
    items: RelationshipItem[]
  }
  conversation_logs: {
    count: number
    files: string[]
  }
  scene?: {
    has_content: boolean
    scene_time: string
    timeline_count: number
    plans_count: number
  }
}

function fmtTs(ts?: number | null): string {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export default function MemoryPage() {
  const [data, setData] = useState<MemoryPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [toast, setToast] = useState<{ text: string; ok: boolean } | null>(null)

  const showToast = useCallback((text: string, ok: boolean) => {
    setToast({ text, ok })
    window.setTimeout(() => setToast(null), 2800)
  }, [])

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<MemoryPayload>('/api/memory')
      setData(res)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    apiFetch<MemoryPayload>('/api/memory')
      .then((res) => {
        if (!cancelled) {
          setData(res)
          setError(null)
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const wipeScope = async (
    scope: 'window' | 'rag' | 'kag' | 'relationships' | 'logs' | 'all',
    label: string,
    prompt: string,
  ) => {
    if (!confirm(prompt)) return
    setBusy(scope)
    try {
      await apiFetch(`/api/memory/${scope}`, { method: 'DELETE' })
      if (scope === 'window' || scope === 'all') {
        const ev = new CustomEvent('mina:erase-chat', { cancelable: true })
        window.dispatchEvent(ev)
        if (!ev.defaultPrevented) {
          await clearRemoteTranscript()
        }
      }
      await load()
      showToast(`Cleared ${label}`, true)
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Wipe failed', false)
    } finally {
      setBusy(null)
    }
  }

  const fullFactoryReset = async () => {
    if (
      !confirm(
        'Full factory reset?\n\nWipes ALL memories (window, RAG, KAG/diary, relationships, scene/timeline, logs) AND resets all Core 10 chemistry, drives, receptors, and mood carryover to clean Big-5 baseline.',
      )
    ) {
      return
    }
    setBusy('factory')
    try {
      await apiFetch('/api/factory-reset', { method: 'POST' })
      const ev = new CustomEvent('mina:erase-chat', { cancelable: true })
      window.dispatchEvent(ev)
      if (!ev.defaultPrevented) {
        await clearRemoteTranscript()
      }
      await load()
      showToast('Full factory reset complete — clean slate', true)
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Reset failed', false)
    } finally {
      setBusy(null)
    }
  }

  if (loading && !data) {
    return (
      <div className="page page-state">
        <StateNotice
          tone="loading"
          title="Inspecting memory stores"
          detail="Reading short-term window, ChromaDB RAG, KAG reflections, and relationship files."
        />
      </div>
    )
  }

  if (!data) {
    return (
      <div className="page page-state">
        <StateNotice
          tone="error"
          title="Can’t load memories"
          detail={offlineDetail(error, 'Start the backend to inspect or clear Mina’s memories.')}
        />
      </div>
    )
  }

  const totalRag = data.rag.episodic_count + data.rag.sliding_count

  return (
    <div className="page page-wide space-y-6">
      <div className="page-head">
        <div>
          <h1 className="page-title">Memories</h1>
          <p className="page-desc">
            Every store Mina reads during a turn — inspect what she remembers or clear any layer
            independently. (Header <em>Clear</em> only hides on-screen chat bubbles.)
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            className="btn btn-soft btn-sm"
            onClick={() => void load()}
            disabled={busy !== null}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            Refresh
          </button>
          <button
            type="button"
            className="btn btn-danger btn-sm"
            onClick={() => void fullFactoryReset()}
            disabled={busy !== null}
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden />
            {busy === 'factory' ? 'Resetting…' : 'Full factory reset'}
          </button>
        </div>
      </div>

      {/* Summary Board */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
        {[
          {
            label: 'Short-term window',
            value: `${data.decoder_window.count} msgs`,
            sub: 'decoder_window.json',
          },
          {
            label: 'Vector RAG',
            value: `${totalRag} docs`,
            sub: `${data.rag.episodic_count} episodic · ${data.rag.sliding_count} sliding`,
          },
          {
            label: 'KAG & Diary',
            value: `${data.kag.count} files`,
            sub: 'REFLECTION / KNOWLEDGE',
          },
          {
            label: 'Relationships',
            value: `${data.relationships.count} files`,
            sub: `${data.relationships.current_user} ×${data.relationships.current_modifier.toFixed(2)}`,
          },
          {
            label: 'Scene & Logs',
            value: `${data.scene?.timeline_count ?? 0} beats`,
            sub: `${data.conversation_logs.count} daily logs`,
          },
        ].map((card) => (
          <div key={card.label} className="surface-raised p-3.5 space-y-1">
            <div className="label text-[9.5px]">{card.label}</div>
            <div className="mono text-base text-[var(--text)]">{card.value}</div>
            <div className="mono text-[10px] text-faint truncate">{card.sub}</div>
          </div>
        ))}
      </div>

      {/* 1. Short-term window */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <MessageSquare className="h-3.5 w-3.5 text-[var(--tone-sense)]" aria-hidden />
            <span className="label">Short-term conversation window</span>
            <Chip>{data.decoder_window.count}</Chip>
          </div>
          {data.decoder_window.count > 0 && (
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() =>
                void wipeScope(
                  'window',
                  'short-term window',
                  'Clear the short-term conversation window, sliding RAG, emotional carryover, and on-screen chat?',
                )
              }
              disabled={busy !== null}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden />
              Clear window
            </button>
          )}
        </div>
        <div className="surface-raised overflow-hidden">
          {data.decoder_window.messages.length === 0 ? (
            <StateNotice
              bare
              compact
              title="Short-term window is empty"
              detail="Mina has no recent turns buffered in decoder_window.json."
            />
          ) : (
            <div className="divide-y divide-[var(--border-subtle)] max-h-80 overflow-y-auto">
              {data.decoder_window.messages.map((m, i) => (
                <div key={i} className="px-4 py-2.5 flex items-start gap-3 text-xs">
                  <Chip
                    tone={m.role === 'assistant' ? 'success' : 'info'}
                    className="shrink-0 mt-0.5"
                  >
                    {m.role || '?'}
                  </Chip>
                  <p className="flex-1 min-w-0 text-secondary whitespace-pre-wrap break-words m-0 leading-relaxed">
                    {m.content}
                  </p>
                  <span className="mono text-[10px] text-faint shrink-0">{fmtTs(m.ts)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* 2. Relationships */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <HeartHandshake className="h-3.5 w-3.5 text-[var(--tone-feel)]" aria-hidden />
            <span className="label">Relationship memory</span>
            <Chip tone="neutral">
              {data.relationships.current_user} ×{data.relationships.current_modifier.toFixed(2)}
            </Chip>
          </div>
          {data.relationships.count > 0 && (
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() =>
                void wipeScope(
                  'relationships',
                  'relationship memory',
                  'Wipe all relationship files and scores? Mina will start back at stranger modifier (0.10).',
                )
              }
              disabled={busy !== null}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden />
              Clear relationships
            </button>
          )}
        </div>
        <div className="surface-raised p-4 space-y-3">
          {data.relationships.items.length === 0 ? (
            <StateNotice
              bare
              compact
              title="No relationship files yet"
              detail="Mina has no saved disposition or relationship scores (stranger baseline 0.10)."
            />
          ) : (
            data.relationships.items.map((rel) => (
              <div key={rel.person} className="inset space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium capitalize text-[var(--text)]">
                    {rel.person}
                  </span>
                  <Chip tone="info" className="mono">
                    modifier ×{rel.modifier.toFixed(3)}
                  </Chip>
                </div>
                <pre className="text-xs leading-relaxed whitespace-pre-wrap break-words mono text-secondary m-0 max-h-60 overflow-y-auto">
                  {rel.content}
                </pre>
              </div>
            ))
          )}
        </div>
      </section>

      {/* 3. KAG (Reflections & Knowledge) */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <BookOpen className="h-3.5 w-3.5 text-[var(--tone-situate)]" aria-hidden />
            <span className="label">KAG · Reflections, Diary & Knowledge</span>
            <Chip>{data.kag.count}</Chip>
          </div>
          {data.kag.count > 0 && (
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() =>
                void wipeScope(
                  'kag',
                  'KAG & diary',
                  'Delete REFLECTION.md, PENDING.md, and all KNOWLEDGE/*.md files?',
                )
              }
              disabled={busy !== null}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden />
              Clear KAG & diary
            </button>
          )}
        </div>
        <div className="surface-raised p-4 space-y-3">
          {data.kag.files.length === 0 ? (
            <StateNotice
              bare
              compact
              title="No KAG files"
              detail="Diary entries (REFLECTION.md) and consolidated knowledge notes appear here."
            />
          ) : (
            data.kag.files.map((file) => (
              <details key={file.name} className="inset">
                <summary className="cursor-pointer flex items-center justify-between gap-2 text-xs font-medium text-[var(--text)]">
                  <span className="mono">{file.name}</span>
                  <span className="mono text-[10.5px] text-faint">
                    {file.chars.toLocaleString()} chars
                  </span>
                </summary>
                <pre className="mt-3 pt-3 border-t border-[var(--border-subtle)] text-xs leading-relaxed whitespace-pre-wrap break-words text-secondary m-0 max-h-72 overflow-y-auto">
                  {file.content}
                </pre>
              </details>
            ))
          )}
        </div>
      </section>

      {/* 4. Vector RAG (ChromaDB) */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Database className="h-3.5 w-3.5 text-[var(--tone-chem)]" aria-hidden />
            <span className="label">Vector Memory · ChromaDB RAG</span>
            <Chip>{totalRag}</Chip>
          </div>
          {totalRag > 0 && (
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() =>
                void wipeScope(
                  'rag',
                  'vector RAG',
                  'Wipe all episodic and sliding-window vector embeddings from ChromaDB?',
                )
              }
              disabled={busy !== null}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden />
              Wipe vector RAG
            </button>
          )}
        </div>
        <div className="surface-raised p-4 space-y-4">
          {totalRag === 0 ? (
            <StateNotice
              bare
              compact
              title="Vector RAG is empty"
              detail="No episodic experiences or sliding chunks stored in ChromaDB."
            />
          ) : (
            <>
              {data.rag.episodic.length > 0 && (
                <div className="space-y-2">
                  <div className="label text-[9.5px]">
                    Episodic experiences ({data.rag.episodic_count})
                  </div>
                  <div className="space-y-1.5 max-h-64 overflow-y-auto">
                    {data.rag.episodic.map((item) => (
                      <div key={item.id} className="inset flex items-start justify-between gap-3 text-xs">
                        <p className="m-0 text-secondary leading-relaxed whitespace-pre-wrap break-words">
                          {item.text}
                        </p>
                        <span className="mono text-[10px] text-faint shrink-0">
                          {fmtTs(item.ts)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {data.rag.sliding.length > 0 && (
                <div className="space-y-2">
                  <div className="label text-[9.5px]">
                    Sliding conversation chunks ({data.rag.sliding_count})
                  </div>
                  <div className="space-y-1.5 max-h-64 overflow-y-auto">
                    {data.rag.sliding.map((item) => (
                      <div key={item.id} className="inset flex items-start justify-between gap-3 text-xs">
                        <p className="m-0 text-secondary leading-relaxed whitespace-pre-wrap break-words line-clamp-4">
                          {item.text}
                        </p>
                        <span className="mono text-[10px] text-faint shrink-0">
                          {fmtTs(item.ts)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </section>

      {/* 5. Daily Conversation & Freetime Logs */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <FileText className="h-3.5 w-3.5 text-muted" aria-hidden />
            <span className="label">Daily Conversation & Consolidation Logs</span>
            <Chip>{data.conversation_logs.count} files</Chip>
          </div>
          {data.conversation_logs.count > 0 && (
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() =>
                void wipeScope(
                  'logs',
                  'conversation logs',
                  'Delete all daily conversation-*.jsonl logs, consolidation state, and freetime logs?',
                )
              }
              disabled={busy !== null}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden />
              Clear logs
            </button>
          )}
        </div>
        <div className="surface p-3.5">
          {data.conversation_logs.files.length === 0 ? (
            <p className="m-0 text-xs text-muted">No daily conversation logs on disk.</p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {data.conversation_logs.files.map((f) => (
                <Chip key={f} className="mono">
                  {f}
                </Chip>
              ))}
            </div>
          )}
        </div>
      </section>

      {toast ? (
        <div className={`toast ${toast.ok ? 'toast-ok' : 'toast-err'}`}>{toast.text}</div>
      ) : null}
    </div>
  )
}
