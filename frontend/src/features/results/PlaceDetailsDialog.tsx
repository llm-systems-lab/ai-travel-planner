import { ExternalLink, Loader2, MapPin, Star } from 'lucide-react'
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

type DetailsState =
  | { status: 'loading' }
  | { status: 'ready'; place: Place }
  | { status: 'error'; message: string }

function humanizeCategory(category: string): string {
  const last = category.split('.').pop() ?? category
  return last.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase())
}

function DetailRow({
  label,
  value,
}: {
  label: string
  value: ReactNode
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
        {label}
      </dt>
      <dd className="text-sm text-slate-800">{value}</dd>
    </div>
  )
}

function PlaceDetailsContent({ place }: { place: Place }) {
  const website = safeUrl(place.website)
  const duration = formatDuration(place.estimated_visit_duration_minutes)
  const categories = place.source_categories ?? []
  const hasCoordinates = place.coordinates_verified

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
          {humanizeCategory(place.category)}
        </span>
        {place.rating !== null ? (
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Star className="size-3.5 text-amber-500" />
            {place.rating}
          </span>
        ) : null}
      </div>

      {place.description ? (
        <p className="text-sm text-slate-700">{place.description}</p>
      ) : (
        <p className="text-sm text-muted-foreground">
          No description is available for this place.
        </p>
      )}

      <dl className="grid gap-3 sm:grid-cols-2">
        {place.address ? (
          <DetailRow label="Address" value={place.address} />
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
                {place.latitude.toFixed(4)}, {place.longitude.toFixed(4)}
              </span>
            ) : (
              'Not verified'
            )
          }
        />
        {categories.length > 0 ? (
          <DetailRow
            label="Categories"
            value={categories.map(humanizeCategory).join(', ')}
          />
        ) : null}
      </dl>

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
        if (active) setState({ status: 'ready', place: details })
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
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{place?.name ?? 'Place details'}</DialogTitle>
          <DialogDescription>
            Details for this place from your trip plan.
          </DialogDescription>
        </DialogHeader>

        {state.status === 'loading' ? (
          <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            Loading details…
          </div>
        ) : state.status === 'error' ? (
          <p className="py-4 text-sm text-destructive">{state.message}</p>
        ) : (
          <PlaceDetailsContent place={state.place} />
        )}
      </DialogContent>
    </Dialog>
  )
}
