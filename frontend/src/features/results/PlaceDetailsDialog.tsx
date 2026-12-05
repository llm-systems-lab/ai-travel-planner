import { Clock, ExternalLink, Loader2, Mail, MapPin, Phone, Star } from 'lucide-react'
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

function PlaceDetailsContent({ details }: { details: PlaceDetailView }) {
  const website = safeUrl(details.website)
  const wikipedia = safeUrl(details.wikipedia)
  const duration = formatDuration(details.estimatedVisitDurationMinutes)
  const categories = details.sourceCategories
  const hasCoordinates =
    details.latitude !== null && details.longitude !== null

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
        {categories.length > 0 ? (
          <DetailRow
            label="Categories"
            value={categories.map(humanizeCategory).join(', ')}
          />
        ) : null}
      </dl>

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
          <PlaceDetailsContent details={state.details} />
        )}
      </DialogContent>
    </Dialog>
  )
}
