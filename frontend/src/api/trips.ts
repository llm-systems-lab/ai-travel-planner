import { USE_MOCK, mockCreateTrip } from '../mocks'
import type { TravelPlan, TravelRequest } from '../types/api'

import { apiRequest } from './client'

/**
 * Generate a travel plan via `POST /api/v1/trips`.
 *
 * When `VITE_USE_MOCK_API=true` (development only) this returns a mock
 * scenario instead of calling the backend; otherwise it performs the real
 * request unchanged.
 */
export function createTrip(request: TravelRequest): Promise<TravelPlan> {
  if (USE_MOCK) {
    return mockCreateTrip()
  }
  return apiRequest<TravelPlan>('/api/v1/trips', {
    method: 'POST',
    body: request,
  })
}
