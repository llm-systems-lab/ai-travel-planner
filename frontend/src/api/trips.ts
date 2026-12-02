import type { TravelPlan, TravelRequest } from '../types/api'

import { apiRequest } from './client'

/** Generate a travel plan via `POST /api/v1/trips`. */
export function createTrip(request: TravelRequest): Promise<TravelPlan> {
  return apiRequest<TravelPlan>('/api/v1/trips', {
    method: 'POST',
    body: request,
  })
}
