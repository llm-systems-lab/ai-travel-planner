import { useEffect } from 'react'

import { format, parseISO } from 'date-fns'
import {
  ArrowRight,
  Bell,
  CalendarDays,
  Check,
  Clock,
  Hotel,
  Loader2,
  MapPin,
  PlaneTakeoff,
  Sparkles,
  Users,
  Wallet,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import { Card } from '@/components/ui/card'

import { TRIP_STAGES } from '../../api/stream'
import type { TripProgressEvent } from '../../api/stream'
import type { TravelRequest } from '../../types/api'

/** Display metadata for each backend stage. */
const STAGE_META: Record<
  string,
  { icon: LucideIcon; title: string; description: string }
> = {
  initializing: {
    icon: Sparkles,
    title: 'Preparing your trip',
    description: 'Validating your request',
  },
  transport: {
    icon: PlaneTakeoff,
    title: 'Searching flights',
    description: 'Comparing available travel options',
  },
  destination: {
    icon: MapPin,
    title: 'Researching the destination',
    description: 'Exploring attractions and places',
  },
  hotel_selection: {
    icon: Hotel,
    title: 'Selecting accommodation',
    description: 'Ranking hotel options',
  },
  itinerary: {
    icon: CalendarDays,
    title: 'Building your itinerary',
    description: 'Planning each day of the trip',
  },
  finalizing: {
    icon: Wallet,
    title: 'Assembling your plan',
    description: 'Calculating costs and final details',
  },
  notification: {
    icon: Bell,
    title: 'Sending notification',
    description: 'Delivering your trip by Telegram',
  },
}

interface StageState {
  status: 'pending' | 'active' | 'done'
  message: string
}

function stageState(stage: string, events: TripProgressEvent[]): StageState {
  let status: StageState['status'] = 'pending'
  let message = ''
  for (const event of events) {
    if (event.stage !== stage) continue
    message = event.message
    if (event.status === 'completed') status = 'done'
    else if (status !== 'done') status = 'active'
  }
  return { status, message }
}

function formatTripDate(value: string): string {
  const parsed = parseISO(value)
  return Number.isNaN(parsed.getTime()) ? value : format(parsed, 'MMM d, yyyy')
}

function TripLoading({
  request,
  events,
}: {
  request: TravelRequest
  events: TripProgressEvent[]
}) {
  // Lock background scrolling while the overlay is open.
  useEffect(() => {
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previous
    }
  }, [])

  const children = request.children_ages?.length ?? 0
  const travelers = request.adults + children
  const travelerLabel = `${travelers} ${travelers === 1 ? 'traveler' : 'travelers'}`

  // The notification stage only appears when the backend actually runs it.
  const visibleStages = TRIP_STAGES.filter(
    (stage) =>
      stage !== 'notification' ||
      events.some((event) => event.stage === 'notification'),
  )

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed inset-0 z-50 flex overflow-y-auto bg-white/70 p-4 backdrop-blur-sm"
    >
      <Card className="m-auto flex w-full max-w-lg flex-col gap-6 rounded-3xl border-0 bg-white p-5 shadow-2xl shadow-slate-900/25 ring-1 ring-slate-200/70 sm:max-w-xl sm:p-8">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-lg font-bold text-slate-900">
            <PlaneTakeoff className="size-5 text-blue-600" />
            TripPilot
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-medium text-blue-700">
            <Sparkles className="size-3.5 motion-safe:animate-pulse" />
            AI planning
          </span>
        </header>

        <div className="rounded-2xl border border-border bg-muted/40 p-4">
          <div className="flex flex-wrap items-center gap-2 text-sm font-medium text-foreground">
            <MapPin className="size-4 shrink-0 text-blue-600" />
            <span>{request.origin}</span>
            <ArrowRight className="size-4 shrink-0 text-muted-foreground" />
            <span>{request.destination}</span>
          </div>
          <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <CalendarDays className="size-3.5 shrink-0" />
              {formatTripDate(request.departure_date)} &ndash;{' '}
              {formatTripDate(request.return_date)}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Users className="size-3.5 shrink-0" />
              {travelerLabel}
            </span>
          </div>
        </div>

        <div className="grid justify-items-center gap-3 text-center">
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">
            Planning your trip
          </h2>
          <p className="max-w-md text-sm text-muted-foreground">
            Your personal travel plan is being prepared. Follow the progress
            below while we search and put everything together.
          </p>
          <div aria-hidden="true" className="flex gap-2">
            {[0, 1, 2].map((dot) => (
              <span
                key={dot}
                className="size-2.5 rounded-full bg-blue-500/80 motion-safe:animate-pulse"
                style={{ animationDelay: `${dot * 200}ms` }}
              />
            ))}
          </div>
        </div>

        {events.length > 0 ? (
          <ul className="grid gap-3 sm:grid-cols-2">
            {visibleStages.map((stage) => {
              const meta = STAGE_META[stage]
              if (!meta) return null
              const { icon: Icon, title, description } = meta
              const { status, message } = stageState(stage, events)
              const active = status === 'active'
              const done = status === 'done'
              return (
                <li
                  key={stage}
                  aria-current={active ? 'step' : undefined}
                  className={`flex items-start gap-3 rounded-2xl border p-3 transition ${
                    active
                      ? 'border-blue-300 bg-blue-50/40'
                      : 'border-border/70 bg-white/60'
                  }`}
                >
                  <span
                    className={`flex size-9 shrink-0 items-center justify-center rounded-xl ${
                      done
                        ? 'bg-emerald-50 text-emerald-600'
                        : active
                          ? 'bg-blue-100 text-blue-700'
                          : 'bg-blue-50 text-blue-600'
                    }`}
                  >
                    <Icon className={active ? 'size-4' : 'size-4 opacity-90'} />
                  </span>
                  <span className="grid gap-0.5">
                    <span className="text-sm font-medium text-foreground">
                      {title}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {message || description}
                    </span>
                  </span>
                  <span className="ml-auto shrink-0">
                    {active ? (
                      <Loader2 className="size-4 motion-safe:animate-spin text-blue-600" />
                    ) : done ? (
                      <Check className="size-4 text-emerald-600" />
                    ) : null}
                  </span>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="text-center text-sm text-muted-foreground">
            Searching flights and hotels, researching places, and assembling
            your itinerary.
          </p>
        )}

        <footer className="flex items-center justify-center gap-2 text-center text-xs text-muted-foreground">
          <Clock className="size-3.5 shrink-0" />
          Good trips take a little planning (usually 4&ndash;5 minutes). Please
          keep this page open.
        </footer>
      </Card>
    </div>
  )
}

export default TripLoading
