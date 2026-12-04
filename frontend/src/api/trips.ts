import type { TravelPlan, TravelRequest } from '../types/api'

import { TRIP_TIMEOUT_MS, apiRequest } from './client'

/**
 * Generate a travel plan via `POST /api/v1/trips`.
 *
 * The backend responds with a flat `TravelPlan` (see the deployed OpenAPI
 * schema), so the response is consumed directly without an envelope. Uses the
 * dedicated `TRIP_TIMEOUT_MS`; the request is never automatically retried, so a
 * timed-out run is not duplicated while the backend may still be executing it.
 */
export function createTrip(request: TravelRequest): Promise<TravelPlan> {
  return apiRequest<TravelPlan>('/api/v1/trips', {
    method: 'POST',
    body: request,
    timeoutMs: TRIP_TIMEOUT_MS,
  })
}
