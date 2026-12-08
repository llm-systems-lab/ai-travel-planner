import type { HotelCategory, HotelOption } from '../../types/api'

import { OVER_BUDGET_MULTIPLIER } from './budget'

/**
 * Stable identity for a hotel: its backend `id`, or a name+dates fallback for
 * plans saved before the backend exposed ids.
 */
export function hotelKey(hotel: HotelOption): string {
  return (
    hotel.id || `${hotel.name}|${hotel.check_in_date}|${hotel.check_out_date}`
  )
}

/** How a hotel's total price compares with the remaining budget. */
export type HotelBudgetFit = 'within' | 'near' | 'over' | 'unknown'

export const HOTEL_FIT_LABEL: Record<HotelBudgetFit, string> = {
  within: 'Within budget',
  near: 'Near budget',
  over: 'Over budget',
  unknown: 'Budget n/a',
}

/**
 * Classify a hotel against the budget remaining after the selected flight.
 *
 * Only hotels priced in `currency` are classified; a missing price or a
 * different currency yields `unknown` rather than a misleading comparison (no
 * conversion is done). Returns `unknown` when no positive budget is available.
 */
export function hotelBudgetFit(
  hotel: HotelOption,
  budget: number | null,
  currency: string,
): HotelBudgetFit {
  if (budget === null || !Number.isFinite(budget) || budget <= 0) return 'unknown'
  if (hotel.price_total === null || hotel.currency !== currency) return 'unknown'
  const price = Number(hotel.price_total)
  if (!Number.isFinite(price)) return 'unknown'
  if (price <= budget) return 'within'
  if (price <= budget * OVER_BUDGET_MULTIPLIER) return 'near'
  return 'over'
}

/** Display order of the backend's hotel categories. */
export const HOTEL_CATEGORY_ORDER: HotelCategory[] = [
  'Budget',
  'Comfort',
  'Premium',
]

export const HOTEL_CATEGORY_META: Record<
  HotelCategory,
  { title: string; hint: string }
> = {
  Budget: {
    title: 'Budget',
    hint: 'Lower-cost stays that make the most of your budget.',
  },
  Comfort: {
    title: 'Comfort',
    hint: 'Mid-range stays balancing price and quality.',
  },
  Premium: {
    title: 'Premium',
    hint: 'Top-quality stays that may exceed your remaining budget.',
  },
}
