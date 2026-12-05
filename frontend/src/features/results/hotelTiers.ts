import type { HotelOption } from '../../types/api'

import { OVER_BUDGET_MULTIPLIER } from './budget'

export type HotelTierId = 'within' | 'near' | 'premium' | 'other'

export interface HotelTier {
  id: HotelTierId
  title: string
  hint: string
  hotels: HotelOption[]
}

const TIER_ORDER: HotelTierId[] = ['within', 'near', 'premium', 'other']

const TIER_TITLES: Record<HotelTierId, string> = {
  within: 'Within budget',
  near: 'Up to 30% over budget',
  premium: 'Premium',
  other: 'Other options',
}

const TIER_HINTS: Record<HotelTierId, string> = {
  within: 'Fits the budget remaining after your selected flight.',
  near: 'Up to 30% above the budget remaining after your selected flight.',
  premium: 'More than 30% above the budget remaining after your selected flight.',
  other: 'Price or currency cannot be compared with your budget.',
}

export interface HotelTiers {
  /** True when hotels could be classified against a comparable budget. */
  grouped: boolean
  /** Only non-empty tiers, in category order. Empty when `grouped` is false. */
  tiers: HotelTier[]
}

/**
 * Group hotels into budget tiers relative to the remaining budget (the trip
 * budget minus the selected flight). Tiers follow the backend's rules:
 * within budget, up to 30% over, and premium (more than 30% over).
 *
 * Only hotels whose total price is known and in `currency` are classified, so
 * amounts in different currencies are never compared. Hotels that cannot be
 * compared are kept in an "Other options" tier rather than hidden, so they can
 * still be selected. Empty tiers are omitted.
 *
 * When no positive budget is available the hotels are not grouped.
 */
export function groupHotelsByBudget(
  hotels: HotelOption[],
  budget: number | null,
  currency: string,
): HotelTiers {
  if (budget === null || !Number.isFinite(budget) || budget <= 0) {
    return { grouped: false, tiers: [] }
  }

  const nearLimit = budget * OVER_BUDGET_MULTIPLIER
  const buckets: Record<HotelTierId, HotelOption[]> = {
    within: [],
    near: [],
    premium: [],
    other: [],
  }

  for (const hotel of hotels) {
    const price = hotel.price_total === null ? null : Number(hotel.price_total)
    if (price === null || !Number.isFinite(price) || hotel.currency !== currency) {
      buckets.other.push(hotel)
    } else if (price <= budget) {
      buckets.within.push(hotel)
    } else if (price <= nearLimit) {
      buckets.near.push(hotel)
    } else {
      buckets.premium.push(hotel)
    }
  }

  const tiers = TIER_ORDER.filter((id) => buckets[id].length > 0).map((id) => ({
    id,
    title: TIER_TITLES[id],
    hint: TIER_HINTS[id],
    hotels: buckets[id],
  }))

  return { grouped: true, tiers }
}
