import { Hotel, Info, PlaneTakeoff, Wallet } from 'lucide-react'

import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'

import type { FlightOption, HotelOption, TravelRequest } from '../../types/api'

import BudgetWarning from './BudgetWarning'
import SectionCard from './SectionCard'
import { compareBudget } from './budget'
import { addAmounts, formatMoney } from './format'

const COST_TOOLTIP =
  'Includes selected flights and accommodation only. Attractions, meals, local transportation and other expenses are not included.'

export default function CostSummary({
  currency,
  flight,
  hotel,
  request,
}: {
  currency: string
  flight: FlightOption | null
  hotel: HotelOption | null
  request: TravelRequest
}) {
  const flightCost = flight ? formatMoney(flight.price, flight.currency) : null
  const hotelCost = hotel ? formatMoney(hotel.price_total, hotel.currency) : null

  const comparable =
    flight !== null &&
    hotel !== null &&
    hotel.price_total !== null &&
    flight.currency === hotel.currency
  const totalAmount =
    comparable && flight && hotel && hotel.price_total !== null
      ? addAmounts(flight.price, hotel.price_total)
      : null
  const total = totalAmount
    ? formatMoney(totalAmount, flight?.currency ?? currency)
    : null

  let estimateHint = 'Estimate for your selected flight and hotel.'
  if (!total) {
    if (flight && hotel) {
      estimateHint =
        hotel.price_total === null
          ? 'Combined estimate unavailable: the selected hotel has no price.'
          : 'Combined estimate unavailable: the selected flight and hotel are not priced in the same currency.'
    } else {
      estimateHint = 'Select a flight and a hotel to see a combined estimate.'
    }
  }

  const budget = compareBudget(flight, hotel, request)

  return (
    <SectionCard
      icon={Wallet}
      title="Estimated Flight & Hotel Cost"
      action={
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label={COST_TOOLTIP}
                className="flex size-6 items-center justify-center rounded-full text-muted-foreground transition hover:text-slate-900"
              >
                <Info className="size-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent className="max-w-xs">
              {COST_TOOLTIP}
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      }
    >
      <div className="flex flex-wrap items-end gap-x-8 gap-y-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Estimated
          </p>
          <p
            className={`text-3xl font-extrabold tracking-tight ${
              total ? 'text-slate-900' : 'text-muted-foreground'
            }`}
          >
            {total ?? 'Unavailable'}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">{estimateHint}</p>
        </div>

        {flightCost || hotelCost ? (
          <div className="flex flex-col gap-1.5 text-sm">
            {flightCost ? (
              <span className="inline-flex items-center gap-2 text-muted-foreground">
                <PlaneTakeoff className="size-4 shrink-0 text-blue-600" />
                Flight{' '}
                <span className="font-semibold text-slate-900">
                  {flightCost}
                </span>
              </span>
            ) : null}
            {hotelCost ? (
              <span className="inline-flex items-center gap-2 text-muted-foreground">
                <Hotel className="size-4 shrink-0 text-blue-600" />
                Hotel{' '}
                <span className="font-semibold text-slate-900">{hotelCost}</span>
              </span>
            ) : null}
          </div>
        ) : null}
      </div>

      {budget && !budget.withinBudget ? <BudgetWarning {...budget} /> : null}
    </SectionCard>
  )
}
