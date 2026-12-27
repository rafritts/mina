'use client'

import { createContext, useContext } from 'react'
import type { StateData } from '../../lib/api'

/** Chat home overrides the shared presence label while a turn runs or stream drops. */
export type StatusOverride = 'thinking' | 'offline' | null

export type WorkspaceChromeApi = {
  state: StateData | null
  stateError: string | null
  lastUpdate: number | null
  setStatusOverride: (value: StatusOverride) => void
  setActiveStageLabel: (label: string | null) => void
  setClearHandler: (fn: (() => void) | null) => void
  setClearDisabled: (disabled: boolean) => void
  rightRailOpen: boolean
  toggleRightRail: () => void
  openScene: () => void
  openTools: () => void
  openPresence: () => void
}

export const WorkspaceChromeContext = createContext<WorkspaceChromeApi | null>(null)

export function useWorkspaceChrome(): WorkspaceChromeApi | null {
  return useContext(WorkspaceChromeContext)
}
