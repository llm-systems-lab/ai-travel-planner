import type { HotelCategory, HotelOption, TravelPlan } from '../../types/api'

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

/** How many hotels each category shows at most in the UI. */
export const MAX_HOTELS_PER_CATEGORY = 5

/**
 * Cap a ranked category to `limit` hotels while preserving the existing ranking.
 *
 * The highest-ranked hotels are kept, but the selected hotel and the
 * AI-recommended hotel (`mustKeepKeys`) are never dropped: a must-keep hotel
 * ranked below the cut replaces the lowest-ranked shown hotel, so the category
 * still shows at most `limit` hotels and the badge/selection stays visible.
 * Used as a display guard for saved plans capped before the backend limit.
 */
export function limitCategoryHotels(
  hotels: HotelOption[],
  mustKeepKeys: (string | null)[],
  limit: number = MAX_HOTELS_PER_CATEGORY,
): HotelOption[] {
  if (limit <= 0 || hotels.length <= limit) return hotels

  const mustKeep = new Set(
    mustKeepKeys.filter((key): key is string => key !== null),
  )
  const shown = new Set<number>()
  for (let index = 0; index < limit; index += 1) shown.add(index)

  for (let index = limit; index < hotels.length; index += 1) {
    const key = hotelKey(hotels[index])
    if (!mustKeep.has(key) || [...shown].some((i) => hotelKey(hotels[i]) === key))
      continue
    const droppable = [...shown]
      .filter((i) => !mustKeep.has(hotelKey(hotels[i])))
      .sort((a, b) => b - a)
    if (droppable.length === 0) break
    shown.delete(droppable[0])
    shown.add(index)
  }

  return [...shown].sort((a, b) => a - b).map((index) => hotels[index])
}

/**
 * Key of the AI-recommended hotel to badge, independent of the current choice.
 *
 * Prefers the backend's fixed `ai_recommended_hotel`; falls back to
 * `selected_hotel` for plans saved before that field existed. Never reads the
 * user's current selection, so re-selecting a hotel does not move the badge.
 */
export function aiRecommendedHotelKey(plan: TravelPlan): string | null {
  const recommended = plan.ai_recommended_hotel ?? plan.selected_hotel
  return recommended ? hotelKey(recommended) : null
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
