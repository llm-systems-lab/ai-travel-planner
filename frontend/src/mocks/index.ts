import { ApiError, ApiNetworkError, ApiTimeoutError } from '../api/client'
import type { TravelPlan } from '../types/api'

import { completePlan } from './complete'
import { incompletePlan } from './incomplete'
import { getMockScenario } from './scenarios'

/** Mock mode is enabled only by the development-only env flag. */
export const USE_MOCK = import.meta.env.VITE_USE_MOCK_API === 'true'

const MOCK_DELAY_MS = 1200

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

/**
 * Resolve the currently selected mock scenario. Mirrors the real
 * `POST /api/v1/trips` contract: it resolves with a `TravelPlan` or throws the
 * same error types the API client throws (502, network, timeout).
 */
export async function mockCreateTrip(): Promise<TravelPlan> {
  const scenario = getMockScenario()
  await delay(MOCK_DELAY_MS)

  switch (scenario) {
    case 'incomplete':
      return incompletePlan
    case 'error':
      throw new ApiError('Travel planning failed. Please try again later.', {
        status: 502,
        detail: 'Travel planning failed. Please try again later.',
      })
    case 'network':
      throw new ApiNetworkError()
    case 'timeout':
      throw new ApiTimeoutError()
    case 'complete':
    default:
      return completePlan
  }
}
