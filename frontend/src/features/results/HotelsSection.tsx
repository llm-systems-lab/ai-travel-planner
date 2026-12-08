import { Check, ExternalLink, Hotel, Loader2, Sparkles, Star } from 'lucide-react'

import { Button } from '@/components/ui/button'

import type { HotelCategory, HotelOption } from '../../types/api'

import { formatDate, formatMoney, nightsBetween, safeUrl } from './format'
import HotelImages from './HotelImages'
import SectionCard from './SectionCard'
import {
  HOTEL_CATEGORY_META,
  HOTEL_CATEGORY_ORDER,
  HOTEL_FIT_LABEL,
  hotelBudgetFit,
  hotelKey,
  limitCategoryHotels,
} from './hotelTiers'
import type { HotelBudgetFit } from './hotelTiers'

const FIT_CLASS: Record<HotelBudgetFit, string> = {
  within: 'bg-emerald-50 text-emerald-700',
  near: 'bg-amber-50 text-amber-700',
  over: 'bg-red-50 text-red-600',
  unknown: 'bg-muted text-muted-foreground',
}

function HotelCard({
  hotel,
  selected,
  recommended,
  fit,
  showFit,
  pending,
  disabled,
  onSelect,
}: {
  hotel: HotelOption
  selected: boolean
  recommended: boolean
  fit: HotelBudgetFit
  showFit: boolean
  pending: boolean
  disabled: boolean
  onSelect: () => void
}) {
  const price = formatMoney(hotel.price_total, hotel.currency)
  const perNight = formatMoney(hotel.price_per_night, hotel.currency)
  const nights = nightsBetween(hotel.check_in_date, hotel.check_out_date)
  const url = safeUrl(hotel.booking_url) ?? safeUrl(hotel.website_url)

  return (
    <div
      className={`flex flex-col gap-2 rounded-2xl border p-3 transition ${
        selected
          ? 'border-blue-600 bg-blue-50/40 ring-2 ring-blue-500/20'
          : 'border-border'
      }`}
    >
      <HotelImages name={hotel.name} images={hotel.images ?? []} />

      <div className="flex flex-wrap items-center gap-2 px-1 pt-1">
        <span className="text-sm font-bold text-slate-900">{hotel.name}</span>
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
            disabled={disabled}
            onClick={onSelect}
            className="min-w-[4.75rem] justify-center rounded-full"
          >
            {pending ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Selecting…
              </>
            ) : selected ? (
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

      <div className="flex flex-col gap-2 px-1">
        {showFit ? (
          <span
            className={`w-fit rounded-full px-2 py-0.5 text-[11px] font-semibold ${
              FIT_CLASS[fit]
            }`}
          >
            {HOTEL_FIT_LABEL[fit]}
          </span>
        ) : null}

        {hotel.rating !== null || hotel.hotel_class !== null ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
            {hotel.rating !== null ? (
              <span className="inline-flex items-center gap-1">
                <Star className="size-3.5 text-amber-500" />
                {hotel.rating}
              </span>
            ) : null}
            {hotel.hotel_class !== null ? (
              <span className="text-muted-foreground">
                {hotel.hotel_class}-star
              </span>
            ) : null}
          </div>
        ) : null}

        {hotel.address ? (
          <p className="text-xs text-muted-foreground">{hotel.address}</p>
        ) : null}

        {price || perNight ? (
          <p className="text-sm">
            {price ? (
              <span className="font-semibold text-slate-900">
                {price}
                {nights
                  ? ` · ${nights} ${nights === 1 ? 'night' : 'nights'}`
                  : ''}
              </span>
            ) : null}
            {price && perNight ? (
              <span className="text-muted-foreground"> · </span>
            ) : null}
            {perNight ? (
              <span className="text-muted-foreground">
                {perNight} / night
              </span>
            ) : null}
          </p>
        ) : null}

        <p className="text-xs text-muted-foreground">
          Check-in {formatDate(hotel.check_in_date) ?? '—'} &middot; Check-out{' '}
          {formatDate(hotel.check_out_date) ?? '—'}
        </p>

        {hotel.amenities.length > 0 ? (
          <ul className="flex flex-wrap gap-1.5">
            {hotel.amenities.slice(0, 6).map((amenity) => (
              <li
                key={amenity}
                className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground"
              >
                {amenity}
              </li>
            ))}
          </ul>
        ) : null}

        {url ? (
          <a
            href={url}
            target="_blank"
            rel="noreferrer noopener"
            className="mt-auto inline-flex items-center gap-1.5 pt-1 text-xs font-medium text-blue-600 hover:underline"
          >
            View hotel
            <ExternalLink className="size-3" />
          </a>
        ) : null}
      </div>
    </div>
  )
}

export default function HotelsSection({
  options,
  categories,
  selectedHotelKey,
  recommendedHotelKey,
  remainingBudget,
  currency,
  onSelect,
  pendingHotelKey,
  error,
}: {
  options: HotelOption[]
  /** Backend grouping; falls back to a flat list when absent/empty. */
  categories?: Record<HotelCategory, HotelOption[]>
  selectedHotelKey: string | null
  recommendedHotelKey: string | null
  /** Budget remaining after the selected flight, or null when unknown. */
  remainingBudget: number | null
  /** Plan currency; used to avoid comparing prices in other currencies. */
  currency: string
  onSelect: (hotel: HotelOption) => void
  /** Identity of the hotel whose selection is in flight, or null. */
  pendingHotelKey: string | null
  /** Selection error message to surface, or null. */
  error: string | null
}) {
  if (options.length === 0) return null

  const showFit = remainingBudget !== null && remainingBudget > 0

  const renderCard = (hotel: HotelOption) => (
    <HotelCard
      key={hotelKey(hotel)}
      hotel={hotel}
      selected={hotelKey(hotel) === selectedHotelKey}
      recommended={hotelKey(hotel) === recommendedHotelKey}
      fit={hotelBudgetFit(hotel, remainingBudget, currency)}
      showFit={showFit}
      pending={pendingHotelKey === hotelKey(hotel)}
      disabled={pendingHotelKey !== null}
      onSelect={() => onSelect(hotel)}
    />
  )

  // Prefer the backend's categories; fall back to a flat list when a saved plan
  // predates `hotel_categories` or none are populated. Each category is capped
  // for display (the backend already caps new plans; this also covers older
  // saved plans), always keeping the selected and AI-recommended hotel visible.
  const groupedSections = categories
    ? HOTEL_CATEGORY_ORDER.map((category) => ({
        category,
        hotels: limitCategoryHotels(categories[category] ?? [], [
          selectedHotelKey,
          recommendedHotelKey,
        ]),
      })).filter((section) => section.hotels.length > 0)
    : []

  return (
    <SectionCard icon={Hotel} title="Hotels">
      {error ? (
        <p className="text-sm font-medium text-destructive" role="alert">
          {error}
        </p>
      ) : null}

      {groupedSections.length > 0 ? (
        <div className="flex flex-col gap-6">
          {groupedSections.map(({ category, hotels }) => {
            const meta = HOTEL_CATEGORY_META[category]
            return (
              <section key={category} className="flex flex-col gap-3">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <h3 className="text-sm font-semibold text-slate-900">
                    {meta.title}
                  </h3>
                  <span className="text-xs text-muted-foreground">
                    {hotels.length}
                  </span>
                  <p className="w-full text-xs text-muted-foreground">
                    {meta.hint}
                  </p>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  {hotels.map(renderCard)}
                </div>
              </section>
            )
          })}
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {options.map(renderCard)}
        </div>
      )}
    </SectionCard>
  )
}
