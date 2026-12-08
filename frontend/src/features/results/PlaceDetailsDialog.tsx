import { Clock, ExternalLink, Mail, MapPin, Phone, Star } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

import type { Place } from '../../types/api'

import { formatDuration, safeUrl } from './format'
import { getPlaceDetails } from './placeDetails'
import type { PlaceDetailView } from './placeDetails'
import StaticMap from './StaticMap'

type DetailsState =
  | { status: 'loading' }
  | { status: 'ready'; details: PlaceDetailView }
  | { status: 'error'; message: string }

function humanizeCategory(category: string): string {
  const last = category.split('.').pop() ?? category
  return last.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase())
}

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
        {label}
      </dt>
      <dd className="text-sm text-slate-800">{value}</dd>
    </div>
  )
}

/** Skeleton mirroring the loaded layout so the dialog doesn't jump while loading. */
function PlaceDetailsSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      className="flex flex-col gap-4"
    >
      <span className="sr-only">Loading details…</span>
      <div className="h-44 w-full animate-pulse rounded-lg bg-muted" />
      <div className="flex items-center gap-2">
        <div className="h-5 w-24 animate-pulse rounded-full bg-muted" />
        <div className="h-5 w-12 animate-pulse rounded-full bg-muted" />
      </div>
      <div className="flex flex-col gap-2">
        <div className="h-3.5 w-full animate-pulse rounded bg-muted" />
        <div className="h-3.5 w-4/5 animate-pulse rounded bg-muted" />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {Array.from({ length: 6 }).map((_, index) => (
          <div key={index} className="flex flex-col gap-1.5">
            <div className="h-2.5 w-16 animate-pulse rounded bg-muted" />
            <div className="h-3.5 w-28 animate-pulse rounded bg-muted" />
          </div>
        ))}
      </div>
      <div className="flex gap-4">
        <div className="h-4 w-24 animate-pulse rounded bg-muted" />
        <div className="h-4 w-20 animate-pulse rounded bg-muted" />
      </div>
    </div>
  )
}

function PlaceDetailsContent({ details }: { details: PlaceDetailView }) {
  const website = safeUrl(details.website)
  const wikipedia = safeUrl(details.wikipedia)
  const duration = formatDuration(details.estimatedVisitDurationMinutes)
  const categories = details.sourceCategories
  const latitude = details.latitude
  const longitude = details.longitude
  const hasCoordinates = latitude !== null && longitude !== null

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        {details.category ? (
          <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
            {humanizeCategory(details.category)}
          </span>
        ) : null}
        {details.rating !== null ? (
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Star className="size-3.5 text-amber-500" />
            {details.rating}
          </span>
        ) : null}
      </div>

      {hasCoordinates ? (
        <StaticMap latitude={latitude} longitude={longitude} label={details.name} />
      ) : null}

      {details.notice ? (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
          {details.notice}
        </p>
      ) : null}

      {details.description ? (
        <p className="text-sm text-slate-700">{details.description}</p>
      ) : (
        <p className="text-sm text-muted-foreground">
          No description is available for this place.
        </p>
      )}

      <dl className="grid gap-3 sm:grid-cols-2">
        {details.address ? (
          <DetailRow label="Address" value={details.address} />
        ) : null}
        {duration ? (
          <DetailRow label="Suggested visit" value={duration} />
        ) : null}
        <DetailRow
          label="Coordinates"
          value={
            hasCoordinates ? (
              <span className="inline-flex items-center gap-1">
                <MapPin className="size-3.5 text-muted-foreground" />
                {details.latitude?.toFixed(4)}, {details.longitude?.toFixed(4)}
              </span>
            ) : (
              'Not verified'
            )
          }
        />
        {details.openingHours ? (
          <DetailRow
            label="Opening hours"
            value={
              <span className="inline-flex items-center gap-1">
                <Clock className="size-3.5 text-muted-foreground" />
                {details.openingHours}
              </span>
            }
          />
        ) : null}
        {details.phone ? (
          <DetailRow
            label="Phone"
            value={
              <span className="inline-flex items-center gap-1">
                <Phone className="size-3.5 text-muted-foreground" />
                {details.phone}
              </span>
            }
          />
        ) : null}
        {details.email ? (
          <DetailRow
            label="Email"
            value={
              <span className="inline-flex items-center gap-1">
                <Mail className="size-3.5 text-muted-foreground" />
                {details.email}
              </span>
            }
          />
        ) : null}
      </dl>

      {categories.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
            Categories
          </span>
          {categories.map((category) => (
            <span
              key={category}
              className="rounded-full bg-muted px-2.5 py-0.5 text-xs text-muted-foreground"
            >
              {humanizeCategory(category)}
            </span>
          ))}
        </div>
      ) : null}

      {website || wikipedia ? (
        <div className="flex flex-wrap gap-4">
          {website ? (
            <a
              href={website}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-blue-600 hover:underline"
            >
              Visit website
              <ExternalLink className="size-3.5" />
            </a>
          ) : null}
          {wikipedia ? (
            <a
              href={wikipedia}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-blue-600 hover:underline"
            >
              Read more
              <ExternalLink className="size-3.5" />
            </a>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

export default function PlaceDetailsDialog({
  place,
  open,
  onOpenChange,
}: {
  place: Place | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [state, setState] = useState<DetailsState>({ status: 'loading' })

  // Drop the previous place's content as soon as the dialog closes so reopening
  // never flashes stale details.
  useEffect(() => {
    if (!open) setState({ status: 'loading' })
  }, [open])

  useEffect(() => {
    if (!open || !place) return
    let active = true
    setState({ status: 'loading' })
    getPlaceDetails(place)
      .then((details) => {
        if (active) setState({ status: 'ready', details })
      })
      .catch((error: unknown) => {
        if (active) {
          setState({
            status: 'error',
            message:
              error instanceof Error
                ? error.message
                : 'Could not load place details.',
          })
        }
      })
    return () => {
      active = false
    }
  }, [open, place])

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="min-h-[min(85vh,535px)] max-h-[85vh] grid-rows-[auto_1fr] gap-4 overflow-hidden sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{place?.name ?? 'Place details'}</DialogTitle>
          <DialogDescription>
            Details for this place from your trip plan.
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 overflow-y-auto pr-1">
          {state.status === 'loading' ? (
            <PlaceDetailsSkeleton />
          ) : state.status === 'error' ? (
            <p className="py-4 text-sm text-destructive">{state.message}</p>
          ) : (
            <PlaceDetailsContent details={state.details} />
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
