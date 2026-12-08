import type { TravelPlan, TravelRequest } from '../types/api'

import {
  ApiError,
  ApiNetworkError,
  apiBaseUrl,
  errorFromResponse,
  throwIfUnauthorized,
} from './client'
import { mockStreamTrip, mocksEnabled } from './mock'
import { clientHeaders } from './clientId'
import { authHeaders } from './token'

/**
 * Stages the backend emits progress for, in canonical order. ``transport`` and
 * ``destination`` run in parallel, so their events can interleave.
 */
export const TRIP_STAGES = [
  'initializing',
  'transport',
  'destination',
  'hotel_selection',
  'itinerary',
  'finalizing',
  'notification',
] as const

export type TripStage = (typeof TRIP_STAGES)[number]

export type TripStageStatus = 'started' | 'completed'

export interface TripProgressEvent {
  stage: string
  status: TripStageStatus
  message: string
}

/** Result of a streaming generation: the plan plus the persisted trip id. */
export interface StreamTripResult {
  plan: TravelPlan
  /** Persisted trip id from the ``completed`` event; null when not persisted. */
  tripId: string | null
}

export interface StreamTripOptions {
  /** Called for each ``progress`` event as it arrives. */
  onProgress?: (event: TripProgressEvent) => void
  /** Optional abort signal; aborting closes the server stream. */
  signal?: AbortSignal
}

interface ParsedFrame {
  event: string
  data: unknown
}

/** Parse one SSE frame (a block between blank lines); comments are ignored. */
function parseFrame(frame: string): ParsedFrame | null {
  let event = 'message'
  const dataLines: string[] = []
  for (const line of frame.split('\n')) {
    if (line.startsWith(':')) continue
    if (line.startsWith('event:')) event = line.slice('event:'.length).trim()
    else if (line.startsWith('data:'))
      dataLines.push(line.slice('data:'.length).replace(/^ /, ''))
  }
  if (dataLines.length === 0) return null
  const raw = dataLines.join('\n')
  try {
    return { event, data: JSON.parse(raw) }
  } catch {
    return { event, data: raw }
  }
}

function asProgress(data: unknown): TripProgressEvent | null {
  if (typeof data !== 'object' || data === null) return null
  const { stage, status, message } = data as Record<string, unknown>
  if (typeof stage !== 'string') return null
  if (status !== 'started' && status !== 'completed') return null
  return { stage, status, message: typeof message === 'string' ? message : '' }
}

/**
 * Generate a trip via `POST /api/v1/trips/stream`, consuming the SSE progress
 * stream and resolving with the `TravelPlan` and the persisted trip id from the
 * `completed` event.
 *
 * Progress events are forwarded to `onProgress`; an `error` event (or a lost
 * connection / non-OK response) rejects. The request is never retried.
 */
export async function streamTrip(
  request: TravelRequest,
  options: StreamTripOptions = {},
): Promise<StreamTripResult> {
  if (mocksEnabled()) {
    return mockStreamTrip(request, options)
  }

  const baseUrl = apiBaseUrl()
  if (!baseUrl) {
    throw new ApiError(
      'VITE_API_BASE_URL is not configured. Copy frontend/.env.example to frontend/.env.',
    )
  }

  const { onProgress, signal } = options
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  }
  Object.assign(headers, authHeaders())
  Object.assign(headers, clientHeaders())

  let response: Response
  try {
    response = await fetch(`${baseUrl}/api/v1/trips/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify(request),
      signal,
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiNetworkError()
  }

  if (!response.ok) {
    throwIfUnauthorized(response.status)
    const text = await response.text().catch(() => '')
    throw errorFromResponse(response.status, text)
  }
  if (!response.body) {
    throw new ApiError('The streaming response had no body.', {
      status: response.status,
    })
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  const outcome: {
    plan: TravelPlan | null
    tripId: string | null
    failure: string | null
  } = {
    plan: null,
    tripId: null,
    failure: null,
  }

  const handleFrame = (frame: string) => {
    const parsed = parseFrame(frame)
    if (!parsed) return
    if (parsed.event === 'progress') {
      const progress = asProgress(parsed.data)
      if (progress) onProgress?.(progress)
    } else if (parsed.event === 'completed') {
      const data = parsed.data as {
        plan?: TravelPlan
        trip_id?: string | null
      } | null
      outcome.plan = data?.plan ?? null
      outcome.tripId =
        typeof data?.trip_id === 'string' && data.trip_id.length > 0
          ? data.trip_id
          : null
    } else if (parsed.event === 'error') {
      const data = parsed.data as { message?: string } | null
      outcome.failure = data?.message ?? 'Trip planning failed.'
    }
  }

  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      if (value) buffer += decoder.decode(value, { stream: true })
      let separator = buffer.indexOf('\n\n')
      while (separator !== -1) {
        handleFrame(buffer.slice(0, separator))
        buffer = buffer.slice(separator + 2)
        separator = buffer.indexOf('\n\n')
      }
    }
    if (buffer.trim().length > 0) handleFrame(buffer)
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiNetworkError(
      'The connection to the planning service was lost. Please try again.',
    )
  } finally {
    reader.releaseLock()
  }

  if (outcome.failure !== null) throw new ApiError(outcome.failure)
  if (!outcome.plan) throw new ApiError('The planning service returned no plan.')
  return { plan: outcome.plan, tripId: outcome.tripId }
}
