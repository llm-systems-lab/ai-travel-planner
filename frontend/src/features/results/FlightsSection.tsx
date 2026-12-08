import { useState } from 'react'

import { parseISO } from 'date-fns'
import {
  Check,
  ChevronDown,
  Clock,
  ExternalLink,
  PlaneLanding,
  PlaneTakeoff,
  Sparkles,
} from 'lucide-react'

import { Button } from '@/components/ui/button'

import type { FlightOption, FlightSegment } from '../../types/api'

import SectionCard from './SectionCard'
import { formatDateTime, formatDuration, formatMoney, safeUrl } from './format'

function Leg({
  label,
  airline,
  flightNumber,
  from,
  to,
  departureAt,
  arrivalAt,
  durationMinutes,
  stops,
}: {
  label: string
  airline: string
  flightNumber: string | null
  from: string
  to: string
  departureAt: string | null
  arrivalAt: string | null
  durationMinutes: number | null
  stops: number | null
}) {
  const departure = formatDateTime(departureAt)
  const arrival = formatDateTime(arrivalAt)
  const duration = formatDuration(durationMinutes)
  const stopsLabel =
    stops === null
      ? null
      : stops === 0
        ? 'Direct'
        : `${stops} ${stops === 1 ? 'stop' : 'stops'}`

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {label === 'Return' ? (
          <PlaneLanding className="size-3.5" />
        ) : (
          <PlaneTakeoff className="size-3.5" />
        )}
        {label}
      </div>
      <div className="flex items-center gap-3">
        <div>
          <p className="text-lg font-bold text-slate-900">{from}</p>
          <p className="text-xs text-muted-foreground">{departure ?? '—'}</p>
        </div>
        <div className="flex flex-1 items-center gap-2 text-muted-foreground">
          <span className="h-px flex-1 bg-border" />
          <PlaneTakeoff className="size-4 shrink-0 text-blue-600" />
          <span className="h-px flex-1 bg-border" />
        </div>
        <div className="text-right">
          <p className="text-lg font-bold text-slate-900">{to}</p>
          <p className="text-xs text-muted-foreground">{arrival ?? '—'}</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="font-medium text-slate-700">
          {airline}
          {flightNumber ? ` · ${flightNumber}` : ''}
        </span>
        {duration ? <span>Duration {duration}</span> : null}
        {stopsLabel ? <span>{stopsLabel}</span> : null}
      </div>
    </div>
  )
}

/** Waiting time between two segments, or null when a timestamp is missing. */
function layoverMinutes(
  previous: FlightSegment,
  next: FlightSegment,
): number | null {
  if (!previous.arrival_at || !next.departure_at) return null
  const arrival = parseISO(previous.arrival_at)
  const departure = parseISO(next.departure_at)
  if (Number.isNaN(arrival.getTime()) || Number.isNaN(departure.getTime())) {
    return null
  }
  const minutes = Math.round((departure.getTime() - arrival.getTime()) / 60000)
  return minutes >= 0 ? minutes : null
}

function SegmentRow({ segment }: { segment: FlightSegment }) {
  const departure = formatDateTime(segment.departure_at)
  const arrival = formatDateTime(segment.arrival_at)
  const duration = formatDuration(segment.duration_minutes)
  const carrier =
    segment.airline || segment.flight_number
      ? `${segment.airline ?? '—'}${segment.flight_number ? ` · ${segment.flight_number}` : ''}`
      : null

  return (
    <div className="flex flex-col gap-1.5 rounded-xl bg-slate-50 px-3 py-2">
      <div className="flex items-center gap-3">
        <div>
          <p className="text-sm font-semibold text-slate-900">
            {segment.departure_airport ?? '—'}
          </p>
          <p className="text-xs text-muted-foreground">{departure ?? '—'}</p>
        </div>
        <div className="flex flex-1 items-center gap-2 text-muted-foreground">
          <span className="h-px flex-1 bg-border" />
          <PlaneTakeoff className="size-3.5 shrink-0 text-blue-600" />
          <span className="h-px flex-1 bg-border" />
        </div>
        <div className="text-right">
          <p className="text-sm font-semibold text-slate-900">
            {segment.arrival_airport ?? '—'}
          </p>
          <p className="text-xs text-muted-foreground">{arrival ?? '—'}</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
        {carrier ? (
          <span className="font-medium text-slate-700">{carrier}</span>
        ) : null}
        {duration ? <span>Duration {duration}</span> : null}
      </div>
    </div>
  )
}

function Layover({
  previous,
  next,
}: {
  previous: FlightSegment
  next: FlightSegment
}) {
  const airport = next.departure_airport ?? previous.arrival_airport
  const wait = formatDuration(layoverMinutes(previous, next))

  return (
    <div className="flex items-center justify-center gap-1.5 py-1 text-xs font-medium text-amber-700">
      <Clock className="size-3.5 shrink-0" />
      <span>
        Layover{airport ? ` at ${airport}` : ''}
        {wait ? ` · ${wait}` : ''}
      </span>
    </div>
  )
}

/** Ordered segments of one direction with layover indicators in between. */
function FlightSegments({ segments }: { segments: FlightSegment[] }) {
  if (segments.length === 0) return null

  return (
    <div className="flex flex-col gap-1.5">
      {segments.map((segment, index) => (
        <div key={index} className="flex flex-col gap-1.5">
          {index > 0 ? (
            <Layover previous={segments[index - 1]} next={segment} />
          ) : null}
          <SegmentRow segment={segment} />
        </div>
      ))}
    </div>
  )
}

export default function FlightsSection({
  options,
  selectedIndex,
  recommendedIndex,
  onSelect,
}: {
  options: FlightOption[]
  selectedIndex: number
  recommendedIndex: number
  onSelect: (index: number) => void
}) {
  const [expanded, setExpanded] = useState<Set<number>>(() => new Set())

  if (options.length === 0) return null

  const toggle = (index: number) =>
    setExpanded((previous) => {
      const next = new Set(previous)
      if (next.has(index)) {
        next.delete(index)
      } else {
        next.add(index)
      }
      return next
    })

  return (
    <SectionCard icon={PlaneTakeoff} title="Flights">
      <div className="flex flex-col gap-4">
        {options.map((flight, index) => {
          const selected = index === selectedIndex
          const recommended = index === recommendedIndex
          const price = formatMoney(flight.price, flight.currency)
          const bookingUrl = safeUrl(flight.booking_url)
          const hasReturn = Boolean(
            flight.return_departure_at ||
              flight.return_departure_airport ||
              flight.return_arrival_airport,
          )
          const outboundSegments = flight.segments ?? []
          const returnSegments = flight.return_segments ?? []
          const hasDetails =
            outboundSegments.length > 0 || returnSegments.length > 0
          const isExpanded = expanded.has(index)
          return (
            <div
              key={index}
              className={`rounded-2xl border p-4 transition ${
                selected
                  ? 'border-blue-600 bg-blue-50/40 ring-2 ring-blue-500/20'
                  : 'border-border'
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-bold text-slate-900">
                  {flight.airline}
                  {flight.flight_number ? ` · ${flight.flight_number}` : ''}
                </span>
                <div className="ml-auto flex items-center gap-2">
                  {recommended ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                      <Sparkles className="size-3" />
                      AI Recommended
                    </span>
                  ) : null}
                  <Button
                    type="button"
                    size="sm"
                    variant={selected ? 'default' : 'outline'}
                    aria-pressed={selected}
                    onClick={() => onSelect(index)}
                    className="min-w-[4.75rem] justify-center rounded-full"
                  >
                    {selected ? (
                      <>
                        <Check className="size-3.5" />
                        Selected
                      </>
                    ) : (
                      'Select'
                    )}
                  </Button>
                </div>
              </div>

              <div className="mt-3 flex flex-col gap-4">
                <Leg
                  label="Outbound"
                  airline={flight.airline}
                  flightNumber={flight.flight_number}
                  from={flight.departure_airport}
                  to={flight.arrival_airport}
                  departureAt={flight.departure_at}
                  arrivalAt={flight.arrival_at}
                  durationMinutes={flight.duration_minutes}
                  stops={flight.stops}
                />
                {hasReturn ? (
                  <Leg
                    label="Return"
                    airline={flight.return_airline ?? flight.airline}
                    flightNumber={flight.return_flight_number}
                    from={flight.return_departure_airport ?? '—'}
                    to={flight.return_arrival_airport ?? '—'}
                    departureAt={flight.return_departure_at}
                    arrivalAt={flight.return_arrival_at}
                    durationMinutes={flight.return_duration_minutes}
                    stops={flight.return_stops}
                  />
                ) : null}
              </div>

              {price ? (
                <p className="mt-3 text-base font-bold text-slate-900">
                  {price}{' '}
                  <span className="text-xs font-normal text-muted-foreground">
                    {hasReturn ? 'round trip' : 'one way'}
                  </span>
                </p>
              ) : null}

              {bookingUrl ? (
                <a
                  href={bookingUrl}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="mt-2 inline-flex items-center gap-1.5 text-xs font-medium text-blue-600 hover:underline"
                >
                  View flight
                  <ExternalLink className="size-3" />
                </a>
              ) : null}

              {hasDetails ? (
                <div className="mt-3 flex flex-col gap-2">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-expanded={isExpanded}
                    onClick={() => toggle(index)}
                    className="w-full justify-between rounded-lg px-2 text-xs text-slate-600"
                  >
                    <span className="font-medium">Flight details</span>
                    <ChevronDown
                      className={`size-4 transition-transform ${
                        isExpanded ? 'rotate-180' : ''
                      }`}
                    />
                  </Button>
                  {isExpanded ? (
                    <div className="flex flex-col gap-3 rounded-xl border border-border p-3">
                      {outboundSegments.length > 0 ? (
                        <div className="flex flex-col gap-2">
                          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                            Outbound
                          </p>
                          <FlightSegments segments={outboundSegments} />
                        </div>
                      ) : null}
                      {hasReturn && returnSegments.length > 0 ? (
                        <div className="flex flex-col gap-2">
                          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                            Return
                          </p>
                          <FlightSegments segments={returnSegments} />
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          )
        })}
      </div>
    </SectionCard>
  )
}
