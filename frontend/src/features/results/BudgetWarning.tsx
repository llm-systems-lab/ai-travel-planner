import { Info } from 'lucide-react'

import type { BudgetComparison } from './budget'
import { formatMoney } from './format'

/**
 * Informational notice (not an error, not an empty state) shown when the
 * selected flight + hotel combination costs more than the requested budget.
 * Visually consistent with the results cards but distinct enough to stand out.
 */
export default function BudgetWarning({
  budget,
  currency,
  total,
  difference,
}: BudgetComparison) {
  const budgetLabel =
    formatMoney(String(budget), currency) ?? `${budget} ${currency}`
  const totalLabel = formatMoney(total, currency) ?? `${total} ${currency}`
  const differenceLabel = formatMoney(difference, currency) ?? `${difference} ${currency}`

  return (
    <div
      role="status"
      className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4"
    >
      <div className="flex items-start gap-3">
        <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-700">
          <Info className="size-4" />
        </span>
        <div className="flex flex-col gap-3">
          <div>
            <p className="text-sm font-semibold text-amber-900">
              No options within your budget
            </p>
            <p className="mt-1 text-sm text-amber-800">
              We couldn&apos;t find a flight and accommodation combination within
              your requested budget. You can still review the available options
              below.
            </p>
          </div>
          <dl className="grid gap-3 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-amber-700/80">
                Requested budget
              </dt>
              <dd className="mt-0.5 font-semibold text-amber-900">
                {budgetLabel}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-amber-700/80">
                Estimated Flight &amp; Hotel Cost
              </dt>
              <dd className="mt-0.5 font-semibold text-amber-900">
                {totalLabel}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-amber-700/80">
                Amount over budget
              </dt>
              <dd className="mt-0.5 font-semibold text-amber-900">
                {differenceLabel}
              </dd>
            </div>
          </dl>
        </div>
      </div>
    </div>
  )
}
