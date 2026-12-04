import type { FlightOption, HotelOption, TravelRequest } from '../../types/api'

import { addAmounts } from './format'

export interface BudgetComparison {
  /** Requested budget amount, expressed in `currency`. */
  budget: number
  /** The budget currency (also the plan/request currency). */
  currency: string
  /** Selected flight + hotel total, as a 2-decimal string. */
  total: string
  /** `total - budget`, as a 2-decimal string (positive when over budget). */
  difference: string
  /** True when the selected combination is at or below the budget. */
  withinBudget: boolean
}

/**
 * Compare the requested budget against the currently selected flight + hotel.
 *
 * Returns `null` whenever the comparison cannot be made reliably:
 * - no positive budget was requested,
 * - either selected option has no price, or
 * - the two prices are not both in the requested currency.
 *
 * Missing prices are never treated as zero, and amounts in different
 * currencies are never compared or added (no currency conversion is available).
 */
export function compareBudget(
  flight: FlightOption | null,
  hotel: HotelOption | null,
  request: TravelRequest,
): BudgetComparison | null {
  const { total_budget: budget, currency } = request
  if (
    budget === null ||
    budget === undefined ||
    !Number.isFinite(budget) ||
    budget <= 0
  ) {
    return null
  }
  if (!flight || !hotel || hotel.price_total === null) return null
  if (flight.currency !== currency || hotel.currency !== currency) return null

  const total = addAmounts(flight.price, hotel.price_total)
  if (total === null) return null
  const totalAmount = Number(total)
  if (!Number.isFinite(totalAmount)) return null

  // Compare and format on the same cent scale so a sub-cent overage cannot
  // render as "0.00" while still flagging the budget as exceeded.
  const totalCents = Math.round(totalAmount * 100)
  const budgetCents = Math.round(budget * 100)

  return {
    budget,
    currency,
    total,
    difference: ((totalCents - budgetCents) / 100).toFixed(2),
    withinBudget: totalCents <= budgetCents,
  }
}
