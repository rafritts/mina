'use client'

import { useEffect, useRef, useState } from 'react'
import type { BodyStateData, SceneSnapshot } from './api'

// --- Event payload types (matching stream_bus.emit in the backend) ---

interface BaseEvent {
  ts?: number
  trace_id?: string
}

export interface StateSnapshotEvent extends BaseEvent {
  type: 'state_snapshot'
  payload: {
    chemicals: Record<string, number>
    second_order: Record<string, number>
    third_order: Record<string, number>
    sleeping: boolean
  }
}

export interface DeltaEvent extends BaseEvent {
  type: 'delta'
  payload: {
    source: string
    preview: string
    deltas: Record<string, number>
    event_override: string | null
  }
}

export interface StimulusLandEvent extends BaseEvent {
  type: 'stimulus_land'
  payload: { preview: string }
}

export interface StageEvent extends BaseEvent {
  type: 'stage'
  payload: { stage: string; label: string }
}

export interface EncoderEvent extends BaseEvent {
  type: 'encoder'
  payload: {
    preview: string
    axes?: Record<string, unknown>
    deltas?: Record<string, number>
    relationship_modifier?: number
    degraded?: boolean
  }
}

export interface BodyStateEvent extends BaseEvent {
  type: 'body_state'
  payload: BodyStateData
}

export interface ContextPillarEvent extends BaseEvent {
  type: 'context_pillar'
  payload: {
    social_context: string
    urgency: string
    notable: string | null
    situational_summary: string
    degraded?: boolean
  }
}

export interface RagHitEvent extends BaseEvent {
  type: 'rag_hit'
  payload: { index: number; excerpt: string; bucket: string }
}

export interface KagSelectionEvent extends BaseEvent {
  type: 'kag_selection'
  payload: { filename: string; excerpt: string }
}

export interface EmotionPillarEvent extends BaseEvent {
  type: 'emotion_pillar'
  payload: {
    dominant_affect: string
    trend: string
    arousal: number
    valence: number
    availability: string
    dominant_drive: string
    emotional_response_texturing: string
    emotional_summary?: string
    somatic?: string
    attention_bias?: string
    effort_budget?: string
    degraded?: boolean
  }
}

export interface ReasoningEvent extends BaseEvent {
  type: 'reasoning'
  payload: {
    approach: string
    tone: string
    internal_reaction: string
    lead_with?: string
    strategy_rationale?: string
    degraded?: boolean
  }
}

export interface SceneUpdateEvent extends BaseEvent {
  type: 'scene_update'
  payload: Partial<SceneSnapshot>
}

export interface ResponseCompleteEvent extends BaseEvent {
  type: 'response_complete'
  payload: {
    text: string
    token_count: number
    skipped?: boolean
  }
}

export interface TurnStatusEvent extends BaseEvent {
  type: 'turn_status'
  payload: {
    status: 'idle' | 'running' | 'error' | string
    turn_id?: string
    user_message?: string
    error?: string
  }
}

export interface TickObsEvent extends BaseEvent {
  type: 'tick_obs'
  payload: Record<string, unknown>
}

export type StreamEvent =
  | StateSnapshotEvent
  | DeltaEvent
  | StimulusLandEvent
  | StageEvent
  | EncoderEvent
  | BodyStateEvent
  | ContextPillarEvent
  | RagHitEvent
  | KagSelectionEvent
  | EmotionPillarEvent
  | ReasoningEvent
  | SceneUpdateEvent
  | ResponseCompleteEvent
  | TurnStatusEvent
  | TickObsEvent

// --- Turn mind state (accumulated while a turn is in flight) ---

export type PillarStageId =
  | 'sense'
  | 'chemistry'
  | 'feel'
  | 'remember'
  | 'situate'
  | 'decide'
  | 'speak'

export interface TurnMind {
  active: boolean
  stage: PillarStageId | null
  stageLabel: string | null
  stimulus: string | null
  encoder: EncoderEvent['payload'] | null
  body?: BodyStateData | null
  emotion: EmotionPillarEvent['payload'] | null
  memory: { type: 'rag' | 'kag'; text: string; bucket?: string }[]
  context: ContextPillarEvent['payload'] | null
  reasoning: ReasoningEvent['payload'] | null
  scene?: Partial<SceneSnapshot> | null
  replyText?: string | null
  startedAt?: number | null
  completedAt?: number | null
  stageTimes?: Record<string, number>
  completed: boolean
  skipped: boolean
}

export const EMPTY_TURN_MIND: TurnMind = {
  active: false,
  stage: null,
  stageLabel: null,
  stimulus: null,
  encoder: null,
  body: null,
  emotion: null,
  memory: [],
  context: null,
  reasoning: null,
  scene: null,
  replyText: null,
  startedAt: null,
  completedAt: null,
  stageTimes: {},
  completed: false,
  skipped: false,
}

function eventMs(event: StreamEvent): number {
  if (typeof event.ts === 'number' && Number.isFinite(event.ts) && event.ts > 0) {
    return event.ts > 1e12 ? Math.round(event.ts) : Math.round(event.ts * 1000)
  }
  return Date.now()
}

function withStageTime(
  existing: Record<string, number> | undefined,
  stage: string | null | undefined,
  ms: number,
): Record<string, number> {
  const next = { ...(existing ?? {}) }
  if (stage && next[stage] == null) {
    next[stage] = ms
  }
  return next
}

export function reduceTurnMind(prev: TurnMind, event: StreamEvent): TurnMind {
  const ms = eventMs(event)
  switch (event.type) {
    case 'stimulus_land':
      return {
        ...EMPTY_TURN_MIND,
        active: true,
        stage: 'sense',
        stageLabel: 'Sensing',
        stimulus: event.payload.preview,
        startedAt: ms,
        stageTimes: { sense: ms },
      }
    case 'stage': {
      const stage = event.payload.stage as PillarStageId
      return {
        ...prev,
        active: true,
        stage,
        stageLabel: event.payload.label,
        startedAt: prev.startedAt ?? ms,
        stageTimes: withStageTime(prev.stageTimes, stage, ms),
      }
    }
    case 'encoder': {
      const nextStage = prev.stage === 'sense' || prev.stage === null ? 'chemistry' : prev.stage
      return {
        ...prev,
        active: true,
        encoder: event.payload,
        stage: nextStage,
        stageLabel:
          prev.stage === 'sense' || prev.stage === null
            ? 'Chemistry settling'
            : prev.stageLabel,
        stageTimes: withStageTime(prev.stageTimes, nextStage, ms),
      }
    }
    case 'body_state':
      return {
        ...prev,
        active: true,
        body: event.payload,
      }
    case 'emotion_pillar': {
      const nextStage = prev.stage ?? 'feel'
      return {
        ...prev,
        active: true,
        emotion: event.payload,
        stage: nextStage,
        stageLabel: prev.stageLabel ?? 'Feeling',
        stageTimes: withStageTime(prev.stageTimes, 'feel', ms),
      }
    }
    case 'rag_hit':
      return {
        ...prev,
        active: true,
        memory: [
          ...prev.memory,
          {
            type: 'rag',
            text: event.payload.excerpt,
            bucket: event.payload.bucket,
          },
        ],
      }
    case 'kag_selection':
      return {
        ...prev,
        active: true,
        memory: [
          ...prev.memory,
          { type: 'kag', text: event.payload.filename || event.payload.excerpt },
        ],
      }
    case 'context_pillar':
      return {
        ...prev,
        active: true,
        context: event.payload,
        stage: prev.stage ?? 'situate',
        stageLabel: prev.stageLabel ?? 'Situating',
        stageTimes: withStageTime(prev.stageTimes, 'situate', ms),
      }
    case 'reasoning':
      return {
        ...prev,
        active: true,
        reasoning: event.payload,
        stage: prev.stage ?? 'decide',
        stageLabel: prev.stageLabel ?? 'Deciding',
        stageTimes: withStageTime(prev.stageTimes, 'decide', ms),
      }
    case 'scene_update':
      return {
        ...prev,
        active: true,
        scene: event.payload,
      }
    case 'response_complete':
      return {
        ...prev,
        active: true,
        completed: true,
        completedAt: ms,
        skipped: Boolean(event.payload.skipped),
        replyText: event.payload.text || null,
        stage: 'speak',
        stageLabel: event.payload.skipped ? 'Silence' : 'Speaking',
        stageTimes: withStageTime(prev.stageTimes, 'speak', ms),
      }
    default:
      return prev
  }
}

// --- Hook ---

export function useStream(onEvent: (e: StreamEvent) => void): { connected: boolean } {
  const [connected, setConnected] = useState(false)
  const onEventRef = useRef(onEvent)

  useEffect(() => {
    onEventRef.current = onEvent
  }, [onEvent])

  useEffect(() => {
    let es: EventSource | null = null
    let backoff = 1000
    let timer: ReturnType<typeof setTimeout> | null = null
    let alive = true

    function connect() {
      if (!alive) return
      es = new EventSource('/api/stream')

      es.onopen = () => {
        setConnected(true)
        backoff = 1000
      }

      es.onmessage = (e: MessageEvent) => {
        try {
          const raw = JSON.parse(e.data as string) as StreamEvent
          onEventRef.current(raw)
        } catch {
          // malformed event — skip
        }
      }

      es.onerror = () => {
        setConnected(false)
        es?.close()
        es = null
        const jitter = backoff * (0.8 + Math.random() * 0.4)
        timer = setTimeout(() => {
          backoff = Math.min(backoff * 2, 30_000)
          connect()
        }, jitter)
      }
    }

    connect()

    return () => {
      alive = false
      if (timer) clearTimeout(timer)
      es?.close()
    }
  }, [])

  return { connected }
}
