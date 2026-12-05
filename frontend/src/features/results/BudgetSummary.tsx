import {
  AlertTriangle,
  CheckCircle2,
  Hotel,
  Info,
  MinusCircle,
  PlaneTakeoff,
  Wallet,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import type { FlightOption, HotelOption } from '../../types/api'

import { summarizeBudget } from './budget'
import type { BudgetState } from './budget'
import { formatMoney } from './format'

const STATE_META: Record<
  BudgetState,
  { label: string; badge: string; bar: string; icon: LucideIcon }
> = {
  incomplete: {
    label: 'Select options',
    badge: 'bg-slate-100 text-slate-600',
    bar: 'bg-slate-400',
    icon: MinusCircle,
  },
  'currency-mismatch': {
    label: 'Currency mismatch',
    badge: 'bg-amber-50 text-amber-700',
    bar: 'bg-slate-400',
    icon: AlertTriangle,
  },
  'no-budget': {
    label: 'No budget set',
    badge: 'bg-slate-100 text-slate-600',
    bar: 'bg-blue-600',
    icon: Info,
  },
  within: {
    label: 'Within budget',
    badge: 'bg-emerald-50 text-emerald-700',
    bar: 'bg-emerald-500',
    icon: CheckCircle2,
  },
  near: {
    label: 'Near budget',
    badge: 'bg-amber-50 text-amber-700',
    bar: 'bg-amber-500',
    icon: AlertTriangle,
  },
  over: {
    label: 'Over budget',
    badge: 'bg-red-50 text-red-700',
    bar: 'bg-red-500',
    icon: AlertTriangle,
  },
}

const STATE_MESSAGE: Record<BudgetState, string | null> = {
  incomplete: 'Select a flight and a hotel to see your combined estimate.',
  'currency-mismatch':
    'The selected flight and hotel are priced in different currencies, so no combined total or budget comparison is available.',
  'no-budget': 'No budget was set; showing the estimated total only.',
  within: null,
  near: 'You are approaching your budget.',
  over: 'This combination is over your budget.',
}

/**
 * Sticky budget summary for the results page. Reflects the currently selected
 * flight and hotel, so it updates immediately when either selection changes.
 * Amounts in different currencies are never added or compared.
 */
export default function BudgetSummary({
  flight,
  hotel,
  budgetInput,
  currency,
}: {
  flight: FlightOption | null
  hotel: HotelOption | null
  budgetInput: number | null | undefined
  currency: string
}) {
  const { state, total, budget, remaining, overspend, ratio } = summarizeBudget(
    flight,
    hotel,
    budgetInput,
    currency,
  )
  const meta = STATE_META[state]
  const StateIcon = meta.icon

  const totalLabel = total ? formatMoney(total, currency) : null
  const flightCost = flight ? formatMoney(flight.price, flight.currency) : null
  const hotelCost = hotel ? formatMoney(hotel.price_total, hotel.currency) : null
  const budgetLabel = budget !== null ? formatMoney(String(budget), currency) : null
  const remainingLabel = remaining !== null ? formatMoney(remaining, currency) : null
  const overspendLabel = overspend !== null ? formatMoney(overspend, currency) : null

  const percent = ratio !== null ? Math.min(ratio, 1) * 100 : 0
  const message = STATE_MESSAGE[state]

  return (
    <div className="sticky top-0 z-30">
      <div className="rounded-2xl border border-slate-200/70 bg-white/95 p-3 shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70 backdrop-blur sm:p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col">
            <span className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
              Estimated total
            </span>
            <span
              className={`text-xl font-extrabold tracking-tight sm:text-2xl ${
                totalLabel ? 'text-slate-900' : 'text-muted-foreground'
              }`}
            >
              {totalLabel ?? 'Unavailable'}
            </span>
          </div>
          <span
            className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${meta.badge}`}
          >
            <StateIcon className="size-3" />
            {meta.label}
          </span>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {flightCost ? (
            <span className="inline-flex items-center gap-1">
              <PlaneTakeoff className="size-3.5 text-blue-600" />
              Flight{' '}
              <b className="font-semibold text-slate-900">{flightCost}</b>
            </span>
          ) : null}
          {hotelCost ? (
            <span className="inline-flex items-center gap-1">
              <Hotel className="size-3.5 text-blue-600" />
              Hotel <b className="font-semibold text-slate-900">{hotelCost}</b>
            </span>
          ) : null}
          {budgetLabel ? (
            <span className="inline-flex items-center gap-1">
              <Wallet className="size-3.5 text-blue-600" />
              Budget <b className="font-semibold text-slate-900">{budgetLabel}</b>
            </span>
          ) : null}
          {remainingLabel ? (
            <span className="text-emerald-600">
              Remaining <b>{remainingLabel}</b>
            </span>
          ) : null}
          {overspendLabel ? (
            <span className="text-red-600">
              Over budget <b>{overspendLabel}</b>
            </span>
          ) : null}
        </div>

        {ratio !== null ? (
          <div
            className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200"
            role="progressbar"
            aria-label="Budget used"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(percent)}
          >
            <div
              className={`h-full rounded-full transition-all ${meta.bar}`}
              style={{ width: `${percent}%` }}
            />
          </div>
        ) : null}

        {message ? (
          <p className="mt-2 text-[11px] text-muted-foreground">{message}</p>
        ) : null}
      </div>
    </div>
  )
}
