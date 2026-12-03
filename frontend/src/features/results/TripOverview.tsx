import { ArrowRight, CalendarDays, RotateCcw, Users } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'

import type { TravelPlan } from '../../types/api'

import { formatDate } from './format'

export default function TripOverview({
  plan,
  onPlanAnother,
}: {
  plan: TravelPlan
  onPlanAnother: () => void
}) {
  const { request } = plan
  const children = request.children_ages?.length ?? 0
  const adultLabel = `${request.adults} ${request.adults === 1 ? 'adult' : 'adults'}`
  const travelerLabel =
    children > 0
      ? `${adultLabel}, ${children} ${children === 1 ? 'child' : 'children'}`
      : adultLabel

  const departure = formatDate(request.departure_date)
  const returnDate = formatDate(request.return_date)

  return (
    <Card className="flex flex-col gap-4 rounded-3xl border-0 bg-white p-6 shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70 sm:p-8">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-semibold text-blue-600">
          Your trip is ready
        </p>
        <Button
          variant="outline"
          size="sm"
          className="shrink-0 rounded-full"
          onClick={onPlanAnother}
        >
          <RotateCcw className="size-4" />
          Plan another trip
        </Button>
      </div>
      <h1 className="flex flex-wrap items-center gap-x-3 gap-y-1 text-2xl font-extrabold tracking-tight text-slate-900 sm:text-3xl">
        <span>{request.origin}</span>
        <ArrowRight className="size-5 shrink-0 text-blue-600 sm:size-6" />
        <span>{request.destination}</span>
      </h1>
      <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-slate-600">
        {departure || returnDate ? (
          <span className="inline-flex items-center gap-2">
            <CalendarDays className="size-4 shrink-0 text-muted-foreground" />
            {departure ?? '—'} &ndash; {returnDate ?? '—'}
          </span>
        ) : null}
        <span className="inline-flex items-center gap-2">
          <Users className="size-4 shrink-0 text-muted-foreground" />
          {travelerLabel}
        </span>
      </div>
    </Card>
  )
}
