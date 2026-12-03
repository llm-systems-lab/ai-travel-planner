import type { TravelPlan, TravelRequest } from '../types/api'

import { apiRequest } from './client'

/**
 * Generate a travel plan via `POST /api/v1/trips`.
 *
 * The backend responds with a flat `TravelPlan` (see the deployed OpenAPI
 * schema), so the response is consumed directly without an envelope.
 */
export function createTrip(request: TravelRequest): Promise<TravelPlan> {
  return apiRequest<TravelPlan>('/api/v1/trips', {
    method: 'POST',
    body: request,
  })
}
