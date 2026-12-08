import { format, parseISO } from 'date-fns'
import {
  ArrowLeft,
  ArrowRight,
  CalendarDays,
  Clock,
  EllipsisVertical,
  History,
  Loader2,
  MapPin,
  RotateCcw,
  Trash2,
  TriangleAlert,
  Users,
  Wallet,
} from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { ApiError } from '../../api/client'
import { deleteTrip, listTrips } from '../../api/trips'
import { useTrip } from '../../state/tripStore'
import type { TripSummary } from '../../types/api'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'

import { staticMapUrl } from '../results/StaticMap'
import { formatMoney } from '../results/format'

/** e.g. "Mon, Dec 15, 2026". */
function formatTripDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = parseISO(value)
  return Number.isNaN(date.getTime()) ? value : format(date, 'EEE, MMM d, yyyy')
}

/** e.g. "Dec 15, 2026, 08:00". */
function formatCreatedAt(value: string): string {
  const date = parseISO(value)
  return Number.isNaN(date.getTime()) ? value : format(date, 'MMM d, yyyy, HH:mm')
}

function travelerLabel(trip: TripSummary): string {
  const total = (trip.adults ?? 0) + (trip.children_ages?.length ?? 0)
  return `${total} ${total === 1 ? 'traveler' : 'travelers'}`
}

function describeError(error: unknown): string {
  if (error instanceof ApiError && error.message) return error.message
  return 'Something went wrong. Please try again.'
}

/** Destination preview: a static map when a key/coordinates exist, else art. */
function DestinationImage({ trip }: { trip: TripSummary }) {
  const [failed, setFailed] = useState(false)
  const url =
    typeof trip.destination_latitude === 'number' &&
    typeof trip.destination_longitude === 'number'
      ? staticMapUrl(trip.destination_latitude, trip.destination_longitude)
      : null

  if (url && !failed) {
    return (
      <img
        src={url}
        alt={`Map of ${trip.destination}`}
        loading="lazy"
        className="h-full w-full object-cover"
        onError={() => setFailed(true)}
      />
    )
  }

  return (
    <div className="flex h-full w-full items-center justify-center bg-linear-to-br from-blue-500 via-blue-400 to-sky-300">
      <MapPin className="size-9 text-white/90" />
    </div>
  )
}

function TripCard({
  trip,
  onOpen,
  onDelete,
}: {
  trip: TripSummary
  onOpen: (trip: TripSummary) => void
  onDelete: (trip: TripSummary) => void
}) {
  const cost = formatMoney(trip.estimated_total_cost, trip.currency)

  return (
    <Card
      className="group flex cursor-pointer flex-col gap-0 overflow-hidden rounded-2xl border-0 bg-white p-0 text-left shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70 transition hover:-translate-y-0.5 hover:shadow-xl hover:shadow-slate-900/10 hover:ring-slate-300"
      onClick={() => onOpen(trip)}
    >
      <div className="relative h-40 w-full overflow-hidden">
        <DestinationImage trip={trip} />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-linear-to-t from-slate-900/50 to-transparent" />
        <span className="absolute bottom-2 left-3 inline-flex items-center gap-1.5 text-sm font-semibold text-white drop-shadow">
          <MapPin className="size-4" />
          {trip.destination}
        </span>
      </div>

      <div className="flex flex-1 flex-col gap-3 p-4">
        <div className="flex items-start justify-between gap-2">
          <h3 className="min-w-0 flex-1 truncate text-base font-bold text-slate-900">
            {trip.origin}
            <span className="mx-1.5 text-blue-600" aria-hidden="true">
              →
            </span>
            {trip.destination}
          </h3>
          <div
            className="-mr-1 -mt-1"
            onClick={(event) => event.stopPropagation()}
          >
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Actions for the trip to ${trip.destination}`}
                >
                  <EllipsisVertical className="size-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem
                  className="text-destructive focus:bg-destructive/10 focus:text-destructive"
                  onSelect={() => onDelete(trip)}
                >
                  <Trash2 className="size-4" />
                  Delete
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>

        <div className="flex flex-col gap-1.5 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <CalendarDays className="size-3.5 shrink-0" />
            {formatTripDate(trip.departure_date)} &ndash;{' '}
            {formatTripDate(trip.return_date)}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <Users className="size-3.5 shrink-0" />
            {travelerLabel(trip)}
          </span>
          {cost ? (
            <span className="inline-flex items-center gap-1.5">
              <Wallet className="size-3.5 shrink-0" />
              {cost}
            </span>
          ) : null}
          <span className="inline-flex items-center gap-1.5">
            <Clock className="size-3.5 shrink-0" />
            Saved {formatCreatedAt(trip.created_at)}
          </span>
        </div>

        <Button
          className="mt-auto h-9 w-full rounded-full"
          onClick={(event) => {
            event.stopPropagation()
            onOpen(trip)
          }}
        >
          View trip
          <ArrowRight className="size-4" />
        </Button>
      </div>
    </Card>
  )
}

function SkeletonGrid() {
  return (
    <div
      aria-hidden="true"
      className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
    >
      {Array.from({ length: 6 }).map((_, index) => (
        <Card
          key={index}
          className="gap-0 overflow-hidden rounded-2xl border-0 bg-white p-0 shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70"
        >
          <div className="h-40 w-full animate-pulse bg-slate-200" />
          <div className="flex flex-col gap-3 p-4">
            <div className="h-5 w-2/3 animate-pulse rounded bg-slate-200" />
            <div className="h-3 w-1/2 animate-pulse rounded bg-slate-200" />
            <div className="h-3 w-2/5 animate-pulse rounded bg-slate-200" />
            <div className="mt-2 h-9 w-full animate-pulse rounded-full bg-slate-200" />
          </div>
        </Card>
      ))}
    </div>
  )
}

/**
 * Lists the current client's saved trips (newest first) as responsive cards.
 * Opening a card routes to `/results?tripId={id}`, where the existing results
 * UI is reused; deleting asks for confirmation. Trips are scoped to the
 * `X-Client-ID` visitor id by the backend.
 */
export default function HistoryPage() {
  const navigate = useNavigate()
  const { clearGeneratedPlan } = useTrip()

  const [trips, setTrips] = useState<TripSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [confirmTrip, setConfirmTrip] = useState<TripSummary | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setTrips(await listTrips())
    } catch (err) {
      setError(describeError(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const openTrip = useCallback(
    (trip: TripSummary) => {
      // Opening a saved trip always loads from the backend, so drop any
      // in-memory "freshly generated" marker first.
      clearGeneratedPlan()
      navigate(`/results?tripId=${encodeURIComponent(trip.id)}`)
    },
    [navigate, clearGeneratedPlan],
  )

  async function confirmDelete() {
    if (!confirmTrip || deletingId) return
    const id = confirmTrip.id
    setDeletingId(id)
    try {
      await deleteTrip(id)
      setTrips((current) => current.filter((trip) => trip.id !== id))
      setConfirmTrip(null)
    } catch (err) {
      setError(describeError(err))
      setConfirmTrip(null)
    } finally {
      setDeletingId(null)
    }
  }

  const hasTrips = trips.length > 0

  return (
    <div className="min-h-screen bg-[#f1f6fd] text-foreground">
      <main className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-8 sm:px-6">
        <Button
          asChild
          variant="ghost"
          size="sm"
          className="-ml-2 w-fit rounded-full text-muted-foreground"
        >
          <Link to="/">
            <ArrowLeft className="size-4" />
            Back
          </Link>
        </Button>

        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-col gap-1">
            <h1 className="flex items-center gap-2 text-2xl font-extrabold tracking-tight text-slate-900 sm:text-3xl">
              <History className="size-6 text-blue-600" />
              My trips
            </h1>
            <p className="text-sm text-muted-foreground">
              Your saved travel plans for this browser, newest first.
            </p>
          </div>
          {hasTrips ? (
            <Button asChild variant="outline" size="sm" className="rounded-full">
              <Link to="/">
                <RotateCcw className="size-4" />
                Plan a trip
              </Link>
            </Button>
          ) : null}
        </div>

        {error ? (
          <Card
            role="alert"
            className="flex flex-col items-start gap-3 rounded-2xl border-0 bg-white p-5 shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70"
          >
            <p className="flex items-center gap-2 text-sm font-medium text-destructive">
              <TriangleAlert className="size-5 shrink-0" />
              {error}
            </p>
            <Button
              variant="outline"
              size="sm"
              className="rounded-full"
              onClick={() => void load()}
            >
              <RotateCcw className="size-4" />
              Retry
            </Button>
          </Card>
        ) : null}

        {loading ? <SkeletonGrid /> : null}

        {!loading && !error && !hasTrips ? (
          <Card className="mx-auto flex w-full max-w-md flex-col items-center gap-4 rounded-2xl border-0 bg-white p-10 text-center shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70">
            <span className="flex size-14 items-center justify-center rounded-full bg-blue-50 text-blue-600">
              <History className="size-7" />
            </span>
            <div className="flex flex-col gap-1">
              <h2 className="text-lg font-bold text-slate-900">
                No saved trips yet
              </h2>
              <p className="text-sm text-muted-foreground">
                Plan your first trip and it will appear here.
              </p>
            </div>
            <Button asChild size="lg" className="h-11 rounded-full px-6">
              <Link to="/">Plan a trip</Link>
            </Button>
          </Card>
        ) : null}

        {!loading && !error && hasTrips ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {trips.map((trip) => (
              <TripCard
                key={trip.id}
                trip={trip}
                onOpen={openTrip}
                onDelete={setConfirmTrip}
              />
            ))}
          </div>
        ) : null}
      </main>

      <Dialog
        open={confirmTrip !== null}
        onOpenChange={(open) => {
          if (!open && !deletingId) setConfirmTrip(null)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this trip?</DialogTitle>
            <DialogDescription>
              {confirmTrip
                ? `“${confirmTrip.origin} → ${confirmTrip.destination}” will be permanently removed.`
                : ''}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={deletingId !== null}
              onClick={() => setConfirmTrip(null)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={deletingId !== null}
              onClick={() => void confirmDelete()}
            >
              {deletingId !== null ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Trash2 className="size-4" />
              )}
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
