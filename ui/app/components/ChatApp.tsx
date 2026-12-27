'use client'

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { motion } from 'framer-motion'
import {
  ArrowUp,
  Check,
  Copy,
  Loader2,
  Pencil,
  RotateCcw,
  Sparkles,
  X,
} from 'lucide-react'
import {
  fetchRemoteChatStore,
  pushRemoteChatStore,
} from '../lib/chat-store-api'
import type { StoredChatMessage } from '../lib/chat-store-file'
import { stripImageMarkup } from '../lib/plain-text'
import {
  EMPTY_TURN_MIND,
  reduceTurnMind,
  useStream,
  type StreamEvent,
  type TurnMind,
} from '../lib/stream'
import { ThoughtStream } from './ThoughtStream'
import { LiveContextRail } from './LiveContextRail'
import { useWorkspaceChrome } from './shell/workspace-chrome'
import { MinaMark } from './MinaMark'

type Role = 'user' | 'assistant'

interface ChatMessage {
  id: string
  role: Role
  content: string
  mind?: TurnMind
}

const LEGACY_STORAGE_KEY = 'mina-chat-messages'
const LEGACY_PREFS_KEY = 'mina-chat-prefs'
const POLL_MS = 4000

function renderMessageBody(content: string) {
  return <span className="whitespace-pre-wrap">{stripImageMarkup(content)}</span>
}

function UserMessage({
  content,
  canEdit,
  onEdit,
}: {
  content: string
  canEdit: boolean
  onEdit: (newContent: string) => void
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(content)
  const taRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (!editing) return
    const el = taRef.current
    if (!el) return
    el.focus()
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`
    const len = el.value.length
    el.setSelectionRange(len, len)
  }, [editing])

  const cancel = () => {
    setEditing(false)
    setDraft(content)
  }

  const save = () => {
    const next = draft.trim()
    if (!next || next === content.trim()) {
      cancel()
      return
    }
    setEditing(false)
    onEdit(next)
  }

  if (editing) {
    return (
      <div className="msg-user-wrap msg-user-wrap-editing">
        <textarea
          ref={taRef}
          className="msg-edit-ta"
          value={draft}
          rows={3}
          onChange={(e) => {
            setDraft(e.target.value)
            const el = e.target
            el.style.height = 'auto'
            el.style.height = `${Math.min(el.scrollHeight, 240)}px`
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.preventDefault()
              cancel()
            }
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
              e.preventDefault()
              save()
            }
          }}
        />
        <div className="flex items-center gap-1.5 pt-1">
          <span className="mono text-[10.5px] text-faint mr-1">⌘/Ctrl+Enter</span>
          <button
            type="button"
            className="btn btn-soft btn-sm"
            onClick={save}
            disabled={!draft.trim()}
          >
            <Check className="h-3.5 w-3.5" aria-hidden />
            Save
          </button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={cancel}>
            <X className="h-3.5 w-3.5" aria-hidden />
            Cancel
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="msg-user-wrap group">
      <div className="msg-user">{renderMessageBody(content)}</div>
      {canEdit ? (
        <div className="opacity-65 group-hover:opacity-100 transition-opacity">
          <button
            type="button"
            className="btn btn-ghost btn-sm h-6 px-2 text-[11px] text-faint hover:text-secondary"
            onClick={() => {
              setDraft(content)
              setEditing(true)
            }}
            title="Edit message & re-run"
            aria-label="Edit message"
          >
            <Pencil className="h-3 w-3" aria-hidden />
            Edit
          </button>
        </div>
      ) : null}
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1400)
    } catch {
      /* ignore */
    }
  }
  return (
    <button
      type="button"
      className="btn btn-ghost btn-sm h-6 px-2 text-[11px] text-faint hover:text-secondary"
      onClick={() => void copy()}
      title="Copy response"
    >
      {copied ? (
        <Check className="h-3 w-3 text-[var(--success)]" aria-hidden />
      ) : (
        <Copy className="h-3 w-3" aria-hidden />
      )}
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

function hasMindContent(mind: TurnMind | undefined): boolean {
  if (!mind) return false
  return Boolean(
    mind.stimulus ||
      mind.encoder ||
      mind.body ||
      mind.emotion ||
      mind.context ||
      mind.reasoning ||
      mind.memory.length > 0 ||
      mind.active,
  )
}

function loadLegacyLocalMessages(): ChatMessage[] {
  if (typeof window === 'undefined') return []
  try {
    const raw = localStorage.getItem(LEGACY_STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as ChatMessage[]
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function clearLegacyLocal() {
  try {
    localStorage.removeItem(LEGACY_STORAGE_KEY)
    localStorage.removeItem(LEGACY_PREFS_KEY)
  } catch {
    /* ignore */
  }
}

function toStored(msgs: ChatMessage[]): StoredChatMessage[] {
  return msgs.map((m) => ({
    id: m.id,
    role: m.role,
    content: stripImageMarkup(m.content),
    ...(m.mind ? { mind: m.mind as StoredChatMessage['mind'] } : {}),
  }))
}

function fromStored(msgs: StoredChatMessage[]): ChatMessage[] {
  return msgs.map((m) => ({
    id: m.id,
    role: m.role,
    content: stripImageMarkup(m.content),
    ...(m.mind ? { mind: m.mind as TurnMind } : {}),
  }))
}

const STARTER_PROMPTS = [
  'Hey Mina — how are you feeling right now?',
  'What have you been thinking about while you were alone?',
  'Tell me honestly — how does today feel from your side?',
]

export function ChatApp() {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [hydrated, setHydrated] = useState(false)
  const [mind, setMind] = useState<TurnMind>(EMPTY_TURN_MIND)
  const [pendingUserText, setPendingUserText] = useState<string | null>(null)
  const [sceneRevision, setSceneRevision] = useState(0)

  const bottomRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const sendingRef = useRef(false)
  const mindRef = useRef<TurnMind>(EMPTY_TURN_MIND)
  const messagesRef = useRef<ChatMessage[]>([])
  const serverPutRevisionRef = useRef(0)
  const serverUpdatedAtRef = useRef(0)
  const dirtyRef = useRef(false)

  useEffect(() => {
    messagesRef.current = messages
  }, [messages])

  const applyRemote = useCallback(
    (store: {
      messages: StoredChatMessage[]
      updatedAt: number
      putRevision: number
    }) => {
      const next = fromStored(store.messages)
      setMessages(next)
      setPendingUserText((cur) => {
        if (!cur) return null
        const last = next[next.length - 1]
        if (last && last.role === 'user' && last.content.trim() === cur.trim()) {
          return null
        }
        // If assistant already landed for this turn, drop optimistic bubble too
        if (last && last.role === 'assistant') return null
        return cur
      })
      serverUpdatedAtRef.current = store.updatedAt
      serverPutRevisionRef.current = store.putRevision
      dirtyRef.current = false
    },
    [],
  )

  const flushRemoteStore = useCallback(
    async (list?: ChatMessage[]): Promise<boolean> => {
      const remote = await fetchRemoteChatStore()
      const baseRevision = remote?.putRevision ?? serverPutRevisionRef.current
      const nextMessages =
        list !== undefined
          ? toStored(list)
          : remote?.messages ?? toStored(messagesRef.current)

      const result = await pushRemoteChatStore(nextMessages, { baseRevision })
      if (result.ok) {
        serverUpdatedAtRef.current = result.store.updatedAt
        serverPutRevisionRef.current = result.store.putRevision
        if (list !== undefined || remote) {
          applyRemote(result.store)
        }
        dirtyRef.current = false
        return true
      }
      if (result.conflict && result.store) {
        applyRemote(result.store)
        return true
      }
      return false
    },
    [applyRemote],
  )

  const pullChatStore = useCallback(async () => {
    const remote = await fetchRemoteChatStore()
    if (!remote) return
    if (
      remote.putRevision === serverPutRevisionRef.current &&
      remote.updatedAt <= serverUpdatedAtRef.current
    ) {
      return
    }
    if (dirtyRef.current) {
      setMessages(fromStored(remote.messages))
      messagesRef.current = fromStored(remote.messages)
      serverUpdatedAtRef.current = remote.updatedAt
      serverPutRevisionRef.current = remote.putRevision
      return
    }
    applyRemote(remote)
  }, [applyRemote])

  const finishTurnSmoothly = useCallback(async () => {
    // Pull persisted transcript FIRST before hiding the live mind to avoid any flicker.
    await pullChatStore()
    setSending(false)
    sendingRef.current = false
    setPendingUserText(null)
    setMind(EMPTY_TURN_MIND)
    mindRef.current = EMPTY_TURN_MIND
    setSceneRevision((r) => r + 1)
  }, [pullChatStore])

  const onStreamEvent = useCallback(
    (event: StreamEvent) => {
      if (event.type === 'scene_update') {
        setSceneRevision((r) => r + 1)
      }

      if (event.type === 'turn_status') {
        const st = event.payload.status
        if (st === 'running') {
          setSending(true)
          sendingRef.current = true
          setError(null)
        } else if (st === 'idle' || st === 'error') {
          if (st === 'error' && event.payload.error) {
            setError(event.payload.error)
          }
          void finishTurnSmoothly()
        }
        return
      }

      if (!sendingRef.current) return
      if (
        event.type === 'stimulus_land' ||
        event.type === 'stage' ||
        event.type === 'encoder' ||
        event.type === 'body_state' ||
        event.type === 'emotion_pillar' ||
        event.type === 'context_pillar' ||
        event.type === 'reasoning' ||
        event.type === 'rag_hit' ||
        event.type === 'kag_selection' ||
        event.type === 'scene_update' ||
        event.type === 'response_complete'
      ) {
        setMind((prev) => {
          const next = reduceTurnMind(prev, event)
          mindRef.current = next
          return next
        })
        if (event.type === 'response_complete') {
          void pullChatStore()
        }
      }
    },
    [finishTurnSmoothly, pullChatStore],
  )

  const { connected } = useStream(onStreamEvent)
  const chrome = useWorkspaceChrome()

  // Observe server turn status
  useEffect(() => {
    if (!hydrated) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | null = null

    const tick = async () => {
      if (cancelled) return
      try {
        const res = await fetch('/api/turn', { cache: 'no-store' })
        if (res.ok) {
          const data = (await res.json()) as {
            status?: string
            error?: string | null
          }
          if (cancelled) return
          const running = data.status === 'running'
          if (running !== sendingRef.current) {
            if (running) {
              setSending(true)
              sendingRef.current = true
              setError(null)
            } else {
              await finishTurnSmoothly()
            }
          }
          if (data.status === 'error' && data.error) {
            setError(data.error)
          }
        }
      } catch {
        /* ignore transient */
      } finally {
        if (!cancelled) {
          const delay = sendingRef.current ? 800 : 2500
          timer = setTimeout(() => void tick(), delay)
        }
      }
    }

    void tick()
    const onVis = () => {
      if (document.visibilityState === 'visible') void tick()
    }
    document.addEventListener('visibilitychange', onVis)
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [hydrated, finishTurnSmoothly])

  // Hydrate shared server store
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const remote = await fetchRemoteChatStore()
        if (cancelled) return

        if (remote && (remote.messages.length > 0 || remote.putRevision > 0)) {
          applyRemote({
            messages: remote.messages,
            updatedAt: remote.updatedAt,
            putRevision: remote.putRevision,
          })
          clearLegacyLocal()
          return
        }

        const legacyMsgs = loadLegacyLocalMessages()
        if (legacyMsgs.length > 0) {
          setMessages(legacyMsgs)
          messagesRef.current = legacyMsgs
          dirtyRef.current = true
          const pushed = await pushRemoteChatStore(toStored(legacyMsgs), {
            baseRevision: remote?.putRevision ?? 0,
          })
          if (pushed.ok) {
            serverUpdatedAtRef.current = pushed.store.updatedAt
            serverPutRevisionRef.current = pushed.store.putRevision
            dirtyRef.current = false
            clearLegacyLocal()
          } else if (pushed.conflict && pushed.store) {
            applyRemote(pushed.store)
            clearLegacyLocal()
          }
        } else if (remote) {
          applyRemote({
            messages: remote.messages,
            updatedAt: remote.updatedAt,
            putRevision: remote.putRevision,
          })
        }
      } catch {
        if (cancelled) return
        const legacyMsgs = loadLegacyLocalMessages()
        if (legacyMsgs.length) setMessages(legacyMsgs)
      } finally {
        if (!cancelled) setHydrated(true)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [applyRemote])

  // Poll transcript from disk
  useEffect(() => {
    if (!hydrated) return
    let timer: ReturnType<typeof setTimeout> | null = null
    let cancelled = false

    const tick = async () => {
      if (cancelled) return
      try {
        if (document.visibilityState === 'visible' || sendingRef.current) {
          await pullChatStore()
        }
      } finally {
        if (!cancelled) {
          const delay = sendingRef.current ? 700 : POLL_MS
          timer = setTimeout(() => void tick(), delay)
        }
      }
    }

    const onVis = () => {
      if (document.visibilityState === 'visible') void tick()
    }
    document.addEventListener('visibilitychange', onVis)
    timer = setTimeout(() => void tick(), 400)

    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [hydrated, pullChatStore])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, sending, mind.stage, mind.encoder, mind.body, mind.emotion, mind.context, mind.reasoning])

  useEffect(() => {
    const onErase = (e: Event) => {
      if (e.cancelable) e.preventDefault()
      setMessages([])
      messagesRef.current = []
      setMind(EMPTY_TURN_MIND)
      mindRef.current = EMPTY_TURN_MIND
      dirtyRef.current = true
      setSceneRevision((r) => r + 1)
      void flushRemoteStore([])
    }
    window.addEventListener('mina:erase-chat', onErase)
    return () => window.removeEventListener('mina:erase-chat', onErase)
  }, [flushRemoteStore])

  const submitTurn = useCallback(
    async (
      text: string,
      opts?: { redo?: boolean; rewindMessage?: string },
    ) => {
      const message = stripImageMarkup(text)
      if (!message) return

      setError(null)
      if (!opts?.redo) {
        setPendingUserText(message)
      }
      const now = Date.now()
      const seedMind: TurnMind = {
        ...EMPTY_TURN_MIND,
        active: true,
        stage: 'sense',
        stageLabel: 'Sensing',
        stimulus: message.slice(0, 280),
        startedAt: now,
        stageTimes: { sense: now },
      }
      setMind(seedMind)
      mindRef.current = seedMind
      setSending(true)
      sendingRef.current = true

      try {
        const res = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            message,
            redo: Boolean(opts?.redo),
            ...(opts?.rewindMessage
              ? { rewind_message: stripImageMarkup(opts.rewindMessage) }
              : {}),
          }),
        })
        const data = (await res.json()) as {
          ok?: boolean
          turn_id?: string
          status?: string
          error?: string
        }
        if (!res.ok) {
          throw new Error(data.error ?? `HTTP ${res.status}`)
        }
        setSending(true)
        sendingRef.current = true
        void pullChatStore()
      } catch (e) {
        setSending(false)
        sendingRef.current = false
        setPendingUserText(null)
        setMind(EMPTY_TURN_MIND)
        mindRef.current = EMPTY_TURN_MIND
        setError(e instanceof Error ? e.message : 'Send failed')
      } finally {
        textareaRef.current?.focus()
      }
    },
    [pullChatStore],
  )

  const send = useCallback(
    async (overrideText?: string) => {
      const text = (overrideText ?? input).trim()
      if (!text || sending) return

      if (!overrideText) {
        setInput('')
        if (textareaRef.current) {
          textareaRef.current.style.height = 'auto'
        }
      }
      await submitTurn(text)
    },
    [input, sending, submitTurn],
  )

  const handleRedo = useCallback(
    async (messageId: string) => {
      if (sending) return
      const idx = messages.findIndex((m) => m.id === messageId)
      if (idx < 0) return
      const target = messages[idx]
      if (target.role !== 'assistant') return

      let userIdx = -1
      for (let i = idx - 1; i >= 0; i--) {
        if (messages[i].role === 'user') {
          userIdx = i
          break
        }
      }
      if (userIdx < 0) {
        setError('Nothing to regenerate from')
        return
      }
      await submitTurn(messages[userIdx].content, { redo: true })
    },
    [sending, messages, submitTurn],
  )

  const handleEdit = useCallback(
    async (messageId: string, newContent: string) => {
      if (sending) return
      const text = newContent.trim()
      if (!text) return

      const idx = messages.findIndex((m) => m.id === messageId)
      if (idx < 0) return
      const target = messages[idx]
      if (target.role !== 'user') return

      let lastUserIdx = -1
      for (let i = messages.length - 1; i >= 0; i--) {
        if (messages[i].role === 'user') {
          lastUserIdx = i
          break
        }
      }
      if (idx !== lastUserIdx) {
        setError('Can only edit the last message')
        return
      }
      if (text === target.content.trim()) return

      await submitTurn(text, {
        redo: true,
        rewindMessage: target.content,
      })
    },
    [sending, messages, submitTurn],
  )

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  const autoResize = () => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }

  const clearView = useCallback(() => {
    if (sendingRef.current) return
    setMessages([])
    messagesRef.current = []
    setError(null)
    setMind(EMPTY_TURN_MIND)
    mindRef.current = EMPTY_TURN_MIND
    dirtyRef.current = true
    void flushRemoteStore([])
  }, [flushRemoteStore])

  const clearViewRef = useRef(clearView)
  useLayoutEffect(() => {
    clearViewRef.current = clearView
  }, [clearView])

  useLayoutEffect(() => {
    if (!chrome) return
    chrome.setClearHandler(() => clearViewRef.current())
    return () => chrome.setClearHandler(null)
  }, [chrome])

  useLayoutEffect(() => {
    if (!chrome) return
    chrome.setClearDisabled(sending || messages.length === 0)
  }, [chrome, sending, messages.length])

  useLayoutEffect(() => {
    if (!chrome) return
    chrome.setStatusOverride(sending ? 'thinking' : !connected ? 'offline' : null)
    chrome.setActiveStageLabel(sending ? mind.stageLabel ?? 'Thinking' : null)
    return () => {
      chrome.setStatusOverride(null)
      chrome.setActiveStageLabel(null)
    }
  }, [chrome, sending, connected, mind.stageLabel])

  const lastAssistantWithMindId = [...messages]
    .reverse()
    .find((m) => m.role === 'assistant' && hasMindContent(m.mind))?.id

  const lastUserMessageId = [...messages]
    .reverse()
    .find((m) => m.role === 'user')?.id

  return (
    <div className="chat-studio">
      {/* Main Conversation & Live Formulation Column */}
      <section className="chat-column">
        <div className="flex-1 overflow-y-auto px-3.5 sm:px-7 py-6">
          <div className="mx-auto max-w-3xl space-y-6">
            {!hydrated ? null : messages.length === 0 && !sending ? (
              <div className="empty">
                <div className="inline-flex items-center justify-center p-3 rounded-2xl surface-raised mb-5">
                  <MinaMark className="h-10 w-10" />
                </div>
                <h1 className="serif text-[28px] font-normal tracking-tight text-[var(--text)] m-0 mb-2">
                  Say something real.
                </h1>
                <p className="text-[13.5px] leading-relaxed text-muted m-0 mb-6">
                  Watch each reply take shape live — appraisal, neurochemistry, body weather,
                  constructed feeling, memory, and internal monologue — before she speaks.
                </p>
                <div className="flex flex-col gap-2 text-left">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => void send(prompt)}
                      className="surface-interactive px-3.5 py-2.5 flex items-center justify-between gap-3 text-[13px] text-secondary hover:text-[var(--text)]"
                    >
                      <span>{prompt}</span>
                      <Sparkles className="h-3.5 w-3.5 text-accent shrink-0 opacity-70" aria-hidden />
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((m) => {
                if (m.role === 'user') {
                  return (
                    <div key={m.id} className="msg-row msg-row-user">
                      <UserMessage
                        content={m.content}
                        canEdit={!sending && m.id === lastUserMessageId}
                        onEdit={(next) => void handleEdit(m.id, next)}
                      />
                    </div>
                  )
                }

                return (
                  <motion.div
                    key={m.id}
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.25 }}
                    className="space-y-2.5"
                  >
                    {hasMindContent(m.mind) && m.mind && (
                      <ThoughtStream
                        mind={m.mind}
                        collapsible
                        defaultOpen={!sending && m.id === lastAssistantWithMindId}
                      />
                    )}
                    <div className="msg-row msg-row-assistant">
                      <div className="msg-assistant-wrap group">
                        <div className="flex items-center gap-2 px-0.5">
                          <MinaMark className="h-4 w-4 rounded-sm" />
                          <span className="serif text-[13px] text-secondary">Mina</span>
                          {m.mind?.emotion?.dominant_affect && (
                            <span className="mono text-[10px] text-faint">
                              · {m.mind.emotion.dominant_affect}
                            </span>
                          )}
                        </div>
                        <div className="msg-assistant-card pl-6">
                          {renderMessageBody(m.content)}
                        </div>
                        {!sending && (
                          <div className="flex items-center gap-1 pl-4 opacity-55 group-hover:opacity-100 transition-opacity">
                            <CopyButton text={m.content} />
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm h-6 px-2 text-[11px] text-faint hover:text-secondary"
                              onClick={() => void handleRedo(m.id)}
                              title="Redo response"
                              aria-label="Redo response"
                            >
                              <RotateCcw className="h-3 w-3" aria-hidden />
                              Redo
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  </motion.div>
                )
              })
            )}

            {/* Optimistic user bubble (0ms feedback before server chat-store sync) */}
            {pendingUserText && (
              <div className="msg-row msg-row-user">
                <div className="msg-user-wrap">
                  <div className="msg-user">{renderMessageBody(pendingUserText)}</div>
                </div>
              </div>
            )}

            {/* Live Formulation Theater while pipeline runs */}
            {sending && (
              <div className="space-y-2.5">
                {mind.active || hasMindContent(mind) ? (
                  <ThoughtStream mind={mind} live />
                ) : (
                  <div className="mind mind-live">
                    <div className="mind-live-bar" />
                    <div className="mind-head">
                      <span className="status-pill" data-tone="busy">
                        <span className="dot dot-pulse" />
                        Starting
                      </span>
                      <span className="mono text-[10.5px] text-faint">Pipeline starting…</span>
                    </div>
                  </div>
                )}
                {mind.completed && mind.replyText && (
                  <motion.div
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.25 }}
                    className="msg-row msg-row-assistant"
                  >
                    <div className="msg-assistant-wrap">
                      <div className="flex items-center gap-2 px-0.5">
                        <MinaMark className="h-4 w-4 rounded-sm" />
                        <span className="serif text-[13px] text-secondary">Mina</span>
                      </div>
                      <div className="msg-assistant-card pl-6">
                        {renderMessageBody(mind.replyText)}
                      </div>
                    </div>
                  </motion.div>
                )}
              </div>
            )}

            {error && <div className="alert alert-error">{error}</div>}

            <div ref={bottomRef} />
          </div>
        </div>

        {/* Floating Composer Dock */}
        <div className="composer-dock">
          <div className="mx-auto max-w-3xl space-y-2">
            <div className="composer">
              <textarea
                ref={textareaRef}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value)
                  autoResize()
                }}
                onKeyDown={onKeyDown}
                placeholder={
                  sending ? 'Mina is formulating a response…' : 'Message Mina…'
                }
                rows={1}
                disabled={sending}
                className="field-area"
                aria-label="Message Mina"
              />
              <button
                type="button"
                className="btn btn-primary h-9 w-9 p-0 rounded-xl shrink-0 mb-0.5"
                onClick={() => void send()}
                disabled={sending || !input.trim()}
                aria-label="Send message"
                title="Send (Enter)"
              >
                {sending ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                ) : (
                  <ArrowUp className="h-4 w-4" aria-hidden />
                )}
              </button>
            </div>
            <div className="flex items-center justify-between px-1 text-[10.5px] mono text-faint">
              <span>Enter to send · Shift+Enter for newline</span>
              <span className="flex items-center gap-1.5">
                <span
                  className="dot"
                  style={{
                    width: 5,
                    height: 5,
                    color: connected ? 'var(--success)' : 'var(--danger)',
                  }}
                />
                {connected ? 'live stream' : 'reconnecting'}
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Right Live Context Rail (xl+, toggleable from header) */}
      {chrome?.rightRailOpen && (
        <LiveContextRail
          state={chrome.state}
          sceneRevision={sceneRevision}
          onOpenScene={chrome.openScene}
          onOpenTools={chrome.openTools}
        />
      )}
    </div>
  )
}
