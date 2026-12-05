import type { FlightOption, HotelOption } from '../../types/api'

import { addAmounts } from './format'

/** Budget is "near" once the estimate reaches this share of the budget. */
export const NEAR_BUDGET_RATIO = 0.9

/** A hotel is "premium" once its price exceeds the budget by more than this. */
export const OVER_BUDGET_MULTIPLIER = 1.3

/**
 * How the currently selected flight + hotel compares with the requested budget.
 *
 * - `incomplete` - a flight and hotel are not both selected / priced.
 * - `currency-mismatch` - the flight and hotel are not priced in the plan
 *   currency, so a combined total is not meaningful (no conversion is done).
 * - `no-budget` - a total is available but the traveller did not set a budget.
 * - `within` - total is below 90% of the budget.
 * - `near` - total is between 90% and 100% of the budget.
 * - `over` - total exceeds the budget.
 */
export type BudgetState =
  | 'incomplete'
  | 'currency-mismatch'
  | 'no-budget'
  | 'within'
  | 'near'
  | 'over'

export interface BudgetSummary {
  state: BudgetState
  /** The plan/request currency these amounts are expressed in. */
  currency: string
  /** Requested budget amount, or null when none was set. */
  budget: number | null
  /** Selected flight + hotel total, as a 2-decimal string, or null. */
  total: string | null
  /** Amount left under budget, as a 2-decimal string, or null. */
  remaining: string | null
  /** Amount over budget, as a 2-decimal string, or null. */
  overspend: string | null
  /** total / budget, used for the progress indicator, or null. */
  ratio: number | null
}

function normalizeBudget(budget: number | null | undefined): number | null {
  if (typeof budget !== 'number' || !Number.isFinite(budget) || budget <= 0) {
    return null
  }
  return budget
}

/**
 * Summarize the selected flight + hotel against the requested budget.
 *
 * Amounts in different currencies are never added or compared: whenever the
 * selected flight or hotel is not in `currency`, the result is explicitly
 * `currency-mismatch` rather than a misleading number. Missing prices are never
 * treated as zero.
 */
export function summarizeBudget(
  flight: FlightOption | null,
  hotel: HotelOption | null,
  budgetInput: number | null | undefined,
  currency: string,
): BudgetSummary {
  const budget = normalizeBudget(budgetInput)
  const base = {
    currency,
    budget,
    total: null,
    remaining: null,
    overspend: null,
    ratio: null,
  } as const

  if (!flight || !hotel || hotel.price_total === null) {
    return { ...base, state: 'incomplete' }
  }
  if (flight.currency !== currency || hotel.currency !== currency) {
    return { ...base, state: 'currency-mismatch' }
  }

  const total = addAmounts(flight.price, hotel.price_total)
  if (total === null) {
    return { ...base, state: 'incomplete' }
  }
  if (budget === null) {
    return { ...base, state: 'no-budget', total }
  }

  // Compare on the same cent scale so a sub-cent overage cannot render as
  // "0.00" while still being flagged as over budget.
  const totalCents = Math.round(Number(total) * 100)
  const budgetCents = Math.round(budget * 100)
  const diffCents = totalCents - budgetCents
  const ratio = budgetCents > 0 ? totalCents / budgetCents : null

  const state: BudgetState =
    diffCents > 0
      ? 'over'
      : ratio !== null && ratio >= NEAR_BUDGET_RATIO
        ? 'near'
        : 'within'

  return {
    currency,
    budget,
    total,
    remaining: diffCents <= 0 ? ((-diffCents) / 100).toFixed(2) : null,
    overspend: diffCents > 0 ? (diffCents / 100).toFixed(2) : null,
    ratio,
    state,
  }
}

/**
 * Remaining amount available for accommodation after the selected flight.
 *
 * Returns null when no positive budget was requested, when the flight price is
 * unavailable, or when the flight is not priced in `currency` (no conversion),
 * so callers never compare amounts across currencies.
 */
export function remainingHotelBudget(
  flight: FlightOption | null,
  budgetInput: number | null | undefined,
  currency: string,
): number | null {
  const budget = normalizeBudget(budgetInput)
  if (budget === null || !flight || flight.currency !== currency) return null
  const price = Number(flight.price)
  if (!Number.isFinite(price)) return null
  return budget - price
}
