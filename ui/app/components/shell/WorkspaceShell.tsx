'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import {
  Compass,
  Menu,
  PanelRight,
  SlidersHorizontal,
  Trash2,
  X,
} from 'lucide-react'
import { clearRemoteTranscript, fetchRemoteChatStore } from '../../lib/chat-store-api'
import { useStatePoller } from '../../lib/hooks/useStatePoller'
import { presenceLabel } from '../../lib/presence'
import type { StateData } from '../../lib/api'
import { ChatContextModal } from '../ChatContextModal'
import { MinaMark } from '../MinaMark'
import { AppHeader } from './AppHeader'
import { AppRoot } from './AppRoot'
import { PresenceSheet } from './PresenceSheet'
import { PrimaryNav } from './PrimaryNav'
import { ToolsSheet } from './ToolsSheet'
import { activeNavItem } from './primary-nav'
import {
  WorkspaceChromeContext,
  type StatusOverride,
  type WorkspaceChromeApi,
} from './workspace-chrome'

function RailPresenceCard({
  state,
  status,
  statusLabel,
  onClick,
}: {
  state: StateData | null
  status: 'live' | 'busy' | 'sleep' | 'off'
  statusLabel: string
  onClick: () => void
}) {
  const mood = Math.round(state?.second_order?.mood_valence ?? 50)
  const energy = Math.round(state?.second_order?.energy ?? 50)
  const warmth = Math.round(state?.second_order?.social_warmth ?? 50)
  const posture = state?.body_state?.posture?.replace(/_/g, ' ')

  return (
    <button
      type="button"
      onClick={onClick}
      className="w-full text-left surface-interactive p-3 space-y-2.5"
      aria-label={`Open Presence details (${statusLabel})`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className="status-pill h-5 px-2 text-[9.5px]"
            data-tone={status}
          >
            <span className={`dot ${status === 'busy' ? 'dot-pulse' : ''}`} />
            <span className="truncate max-w-[7.25rem]">{statusLabel}</span>
          </span>
        </div>
        {posture && (
          <span className="mono text-[9.5px] text-faint capitalize truncate">
            {posture}
          </span>
        )}
      </div>

      {state ? (
        <div className="grid grid-cols-3 gap-2 pt-0.5">
          {[
            { label: 'Mood', val: mood, color: 'var(--accent)' },
            { label: 'Energy', val: energy, color: 'var(--success)' },
            { label: 'Warmth', val: warmth, color: 'var(--tone-feel)' },
          ].map((m) => (
            <div key={m.label} className="space-y-1">
              <div className="flex items-center justify-between text-[9.5px]">
                <span className="text-faint">{m.label}</span>
                <span className="mono text-secondary">{m.val}</span>
              </div>
              <div className="metric-track" style={{ height: 3 }}>
                <div
                  className="metric-fill"
                  style={{
                    width: `${Math.min(100, Math.max(0, m.val))}%`,
                    background: m.color,
                  }}
                />
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="m-0 text-[11px] text-faint">Connecting to neurosim…</p>
      )}
    </button>
  )
}

export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const { state, error, lastUpdate } = useStatePoller()

  const [navPath, setNavPath] = useState<string | null>(null)
  const navOpen = navPath === pathname
  const [presenceOpen, setPresenceOpen] = useState(false)
  const [toolsOpen, setToolsOpen] = useState(false)
  const [sceneOpen, setSceneOpen] = useState(false)
  const [statusOverride, setStatusOverride] = useState<StatusOverride>(null)
  const [activeStageLabel, setActiveStageLabel] = useState<string | null>(null)
  const [clearDisabled, setClearDisabled] = useState(false)
  const [chatOwnsClear, setChatOwnsClear] = useState(false)
  const [remoteEmpty, setRemoteEmpty] = useState(true)
  const [rightRailOpen, setRightRailOpen] = useState(true)

  const clearRef = useRef<(() => void) | null>(null)

  useEffect(() => {
    const id = window.setTimeout(() => {
      try {
        const saved = localStorage.getItem('mina-studio-context-rail')
        if (saved === '0') setRightRailOpen(false)
      } catch {
        /* ignore */
      }
    }, 0)
    return () => window.clearTimeout(id)
  }, [])

  const toggleRightRail = useCallback(() => {
    setRightRailOpen((prev) => {
      const next = !prev
      try {
        localStorage.setItem('mina-studio-context-rail', next ? '1' : '0')
      } catch {
        /* ignore */
      }
      return next
    })
  }, [])

  const openScene = useCallback(() => {
    setNavPath(null)
    setPresenceOpen(false)
    setToolsOpen(false)
    setSceneOpen(true)
  }, [])

  const openTools = useCallback(() => {
    setNavPath(null)
    setPresenceOpen(false)
    setSceneOpen(false)
    setToolsOpen(true)
  }, [])

  const openPresence = useCallback(() => {
    setNavPath(null)
    setToolsOpen(false)
    setSceneOpen(false)
    setPresenceOpen(true)
  }, [])

  const setClearHandler = useCallback((fn: (() => void) | null) => {
    clearRef.current = fn
    setChatOwnsClear(Boolean(fn))
  }, [])

  const chrome = useMemo<WorkspaceChromeApi>(
    () => ({
      state,
      stateError: error,
      lastUpdate,
      setStatusOverride,
      setActiveStageLabel,
      setClearHandler,
      setClearDisabled,
      rightRailOpen,
      toggleRightRail,
      openScene,
      openTools,
      openPresence,
    }),
    [
      state,
      error,
      lastUpdate,
      setClearHandler,
      rightRailOpen,
      toggleRightRail,
      openScene,
      openTools,
      openPresence,
    ],
  )

  useEffect(() => {
    const onResize = () => {
      if (window.innerWidth >= 768) setNavPath(null)
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  useEffect(() => {
    if (chatOwnsClear) return
    let cancelled = false
    void fetchRemoteChatStore().then((store) => {
      if (cancelled) return
      setRemoteEmpty(!store || store.messages.length === 0)
    })
    return () => {
      cancelled = true
    }
  }, [pathname, chatOwnsClear])

  const overlayOpen = navOpen || presenceOpen || toolsOpen || sceneOpen
  useEffect(() => {
    if (!overlayOpen) return
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = prev
    }
  }, [overlayOpen])

  useEffect(() => {
    if (!navOpen && !presenceOpen && !toolsOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setNavPath(null)
      setPresenceOpen(false)
      setToolsOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navOpen, presenceOpen, toolsOpen])

  const onClear = () => {
    if (clearRef.current) {
      clearRef.current()
      return
    }
    void clearRemoteTranscript().then((ok) => {
      if (ok) setRemoteEmpty(true)
    })
  }

  let status: 'live' | 'busy' | 'sleep' | 'off' = 'off'
  let statusLabel = '…'
  if (statusOverride === 'thinking') {
    status = 'busy'
    statusLabel = activeStageLabel ? activeStageLabel : 'Thinking'
  } else if (statusOverride === 'offline') {
    status = 'off'
    statusLabel = 'Offline'
  } else {
    status = error ? 'off' : state?.sleeping ? 'sleep' : state ? 'live' : 'off'
    statusLabel = state ? presenceLabel(state) : status === 'off' ? 'Offline' : '…'
  }

  const ambientMood =
    status === 'busy'
      ? 'thinking'
      : status === 'sleep'
        ? 'sleeping'
        : presenceLabel(state).toLowerCase()

  const isChat = pathname === '/'
  const navMeta = activeNavItem(pathname)
  const clearIsDisabled = chatOwnsClear ? clearDisabled : remoteEmpty

  const railContent = (onNavigate?: () => void) => (
    <>
      <div className="px-3.5 pt-3.5 pb-3 border-b border-[var(--border-subtle)] space-y-3">
        <div className="flex items-center justify-between gap-2">
          <Link
            href="/"
            onClick={onNavigate}
            className="flex items-center gap-2.5 no-underline group"
          >
            <MinaMark className="h-7 w-7 transition-transform group-hover:scale-105" />
            <div className="leading-tight">
              <div className="serif text-[17px] tracking-tight text-[var(--text)]">
                Mina
              </div>
              <div className="mono text-[9.5px] text-faint tracking-wider uppercase">
                Helium · Core 10
              </div>
            </div>
          </Link>
          {onNavigate && (
            <button
              type="button"
              className="btn btn-ghost btn-sm px-1.5"
              aria-label="Close menu"
              onClick={onNavigate}
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <RailPresenceCard
          state={state}
          status={status}
          statusLabel={statusLabel}
          onClick={() => {
            onNavigate?.()
            openPresence()
          }}
        />
      </div>

      <nav className="flex-1 overflow-y-auto px-2.5 py-3.5" aria-label="Primary">
        <PrimaryNav onNavigate={onNavigate} />
      </nav>

      <div className="p-2.5 border-t border-[var(--border-subtle)] grid grid-cols-2 gap-1.5">
        <button
          type="button"
          className="btn btn-soft btn-sm justify-center"
          onClick={() => {
            onNavigate?.()
            openScene()
          }}
        >
          <Compass className="h-3.5 w-3.5 opacity-80" aria-hidden />
          Scene
        </button>
        <button
          type="button"
          className="btn btn-soft btn-sm justify-center"
          onClick={() => {
            onNavigate?.()
            openTools()
          }}
        >
          <SlidersHorizontal className="h-3.5 w-3.5 opacity-80" aria-hidden />
          Tools
        </button>
      </div>
    </>
  )

  const headerActions = (
    <>
      {isChat && (
        <button
          type="button"
          className="btn btn-ghost btn-sm hidden xl:inline-flex"
          data-active={rightRailOpen ? 'true' : 'false'}
          onClick={toggleRightRail}
          title={rightRailOpen ? 'Hide live body & scene panel' : 'Show live body & scene panel'}
          aria-pressed={rightRailOpen}
        >
          <PanelRight className="h-3.5 w-3.5" aria-hidden />
          <span className="hidden 2xl:inline">Live panel</span>
        </button>
      )}
      <button
        type="button"
        className="btn btn-ghost btn-sm"
        onClick={openScene}
        title="Live scene & narrative continuity"
      >
        <Compass className="h-3.5 w-3.5 sm:hidden" aria-hidden />
        <span className="hidden sm:inline">Scene</span>
      </button>
      {isChat && (
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={onClear}
          disabled={clearIsDisabled}
          title="Hide chat transcript on screen only (does not wipe Mina’s memories — use Memories or Tools → Full factory reset)"
        >
          <Trash2 className="h-3.5 w-3.5 sm:hidden" aria-hidden />
          <span className="hidden sm:inline">Clear</span>
        </button>
      )}
      <button
        type="button"
        className="btn btn-soft btn-sm"
        aria-haspopup="dialog"
        aria-expanded={toolsOpen}
        onClick={openTools}
      >
        <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden />
        <span className="hidden sm:inline">Tools</span>
      </button>
    </>
  )

  return (
    <WorkspaceChromeContext.Provider value={chrome}>
      <AppRoot mood={ambientMood}>
        <div className="app-body">
          <aside className="studio-rail">{railContent()}</aside>

          <div className="studio-main-col">
            <AppHeader
              title={navMeta.label}
              subtitle={navMeta.subtitle}
              status={status}
              statusLabel={statusLabel}
              statusExpanded={presenceOpen}
              onStatusClick={openPresence}
              menu={
                <button
                  type="button"
                  className="btn btn-ghost btn-sm px-1.5 nav-menu-btn"
                  aria-label="Open menu"
                  aria-expanded={navOpen}
                  aria-haspopup="dialog"
                  onClick={() => {
                    setPresenceOpen(false)
                    setToolsOpen(false)
                    setSceneOpen(false)
                    setNavPath(pathname)
                  }}
                >
                  <Menu className="h-4 w-4" aria-hidden />
                </button>
              }
              actions={headerActions}
            />
            <div className="shell-main">{children}</div>
          </div>
        </div>

        {navOpen && (
          <div className="nav-drawer-backdrop">
            <div className="nav-drawer" role="dialog" aria-modal="true" aria-label="Primary">
              {railContent(() => setNavPath(null))}
            </div>
            <button
              type="button"
              className="flex-1 border-0 bg-transparent cursor-default"
              aria-label="Close menu"
              onClick={() => setNavPath(null)}
            />
          </div>
        )}

        <PresenceSheet
          open={presenceOpen}
          onClose={() => setPresenceOpen(false)}
          state={state}
          error={error}
          lastUpdate={lastUpdate}
        />
        <ToolsSheet open={toolsOpen} onClose={() => setToolsOpen(false)} />
        <ChatContextModal open={sceneOpen} onClose={() => setSceneOpen(false)} />
      </AppRoot>
    </WorkspaceChromeContext.Provider>
  )
}
