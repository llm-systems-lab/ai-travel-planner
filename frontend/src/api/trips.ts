import type { TripRecord, TripSummary, TravelRequest } from '../types/api'

import { DEFAULT_TIMEOUT_MS, TRIP_TIMEOUT_MS, apiRequest } from './client'

/**
 * History calls use the app default timeout: they are quick on a warm backend,
 * but a Render cold start can take much longer than a fail-fast timeout, which
 * would otherwise cancel the request. (`createTrip` uses `TRIP_TIMEOUT_MS`.)
 */
export const HISTORY_TIMEOUT_MS = DEFAULT_TIMEOUT_MS

interface SignalOption {
  signal?: AbortSignal
}

/**
 * Generate a travel plan via `POST /api/v1/trips`.
 *
 * The backend responds with the saved trip record (`TripRecord`: `id` + `plan`),
 * so the caller gets the persisted trip id along with the plan. `id` is `null`
 * when persistence is not configured on the backend. Uses the dedicated
 * `TRIP_TIMEOUT_MS`; the request is never automatically retried, so a timed-out
 * run is not duplicated while the backend may still be executing it.
 *
 * This is also the endpoint the backend persists from, so the generated trip
 * appears in the client's history (keyed by the `X-Client-ID` header).
 */
export function createTrip(
  request: TravelRequest,
  options: SignalOption = {},
): Promise<TripRecord> {
  return apiRequest<TripRecord>('/api/v1/trips', {
    method: 'POST',
    body: request,
    timeoutMs: TRIP_TIMEOUT_MS,
    signal: options.signal,
  })
}

/** List the client's saved trips, newest first (`GET /api/v1/trips`). */
export function listTrips(options: SignalOption = {}): Promise<TripSummary[]> {
  return apiRequest<TripSummary[]>('/api/v1/trips', {
    timeoutMs: HISTORY_TIMEOUT_MS,
    signal: options.signal,
  })
}

/** Retrieve a saved trip with its full plan (`GET /api/v1/trips/{id}`). */
export function getTrip(
  tripId: string,
  options: SignalOption = {},
): Promise<TripRecord> {
  return apiRequest<TripRecord>(`/api/v1/trips/${encodeURIComponent(tripId)}`, {
    timeoutMs: HISTORY_TIMEOUT_MS,
    signal: options.signal,
  })
}

/** Delete a saved trip (`DELETE /api/v1/trips/{id}`; the backend replies 204). */
export function deleteTrip(
  tripId: string,
  options: SignalOption = {},
): Promise<void> {
  return apiRequest<void>(`/api/v1/trips/${encodeURIComponent(tripId)}`, {
    method: 'DELETE',
    timeoutMs: HISTORY_TIMEOUT_MS,
    signal: options.signal,
  })
}

/**
 * Select a saved hotel by its stable id (`POST /api/v1/trips/{id}/hotel`).
 *
 * Re-selects the hotel on the saved trip without regenerating it: the backend
 * updates `selected_hotel`, recomputes `estimated_total_cost` and the budget
 * note, persists the plan and returns the updated `TripRecord`. The original
 * `hotel_options` order and `hotel_categories` are preserved, so the new
 * selection keeps its existing position. Scoped to the `X-Client-ID` header by
 * the API client.
 */
export function selectTripHotel(
  tripId: string,
  hotelId: string,
  options: SignalOption = {},
): Promise<TripRecord> {
  return apiRequest<TripRecord>(
    `/api/v1/trips/${encodeURIComponent(tripId)}/hotel`,
    {
      method: 'POST',
      body: { hotel_id: hotelId },
      timeoutMs: HISTORY_TIMEOUT_MS,
      signal: options.signal,
    },
  )
}
