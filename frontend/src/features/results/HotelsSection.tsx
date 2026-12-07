import { Check, ExternalLink, Hotel, Sparkles, Star } from 'lucide-react'

import { Button } from '@/components/ui/button'

import type { HotelOption } from '../../types/api'

import { formatDate, formatMoney, nightsBetween, safeUrl } from './format'
import HotelImages from './HotelImages'
import SectionCard from './SectionCard'
import { groupHotelsByBudget } from './hotelTiers'

function HotelCard({
  hotel,
  selected,
  recommended,
  onSelect,
}: {
  hotel: HotelOption
  selected: boolean
  recommended: boolean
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
            onClick={onSelect}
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

      <div className="flex flex-col gap-2 px-1">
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
  selectedIndex,
  recommendedIndex,
  remainingBudget,
  currency,
  onSelect,
}: {
  options: HotelOption[]
  selectedIndex: number
  recommendedIndex: number
  /** Budget remaining after the selected flight, or null when unknown. */
  remainingBudget: number | null
  /** Plan currency; used to avoid comparing prices in other currencies. */
  currency: string
  onSelect: (index: number) => void
}) {
  if (options.length === 0) return null

  const indexByHotel = new Map(options.map((hotel, index) => [hotel, index]))
  const renderCard = (hotel: HotelOption) => {
    const index = indexByHotel.get(hotel) ?? -1
    return (
      <HotelCard
        key={`${hotel.name}-${index}`}
        hotel={hotel}
        selected={index === selectedIndex}
        recommended={index === recommendedIndex}
        onSelect={() => onSelect(index)}
      />
    )
  }

  const { grouped, tiers } = groupHotelsByBudget(
    options,
    remainingBudget,
    currency,
  )

  return (
    <SectionCard icon={Hotel} title="Hotels">
      {grouped ? (
        <div className="flex flex-col gap-6">
          {tiers.map((tier) => (
            <section key={tier.id} className="flex flex-col gap-3">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <h3 className="text-sm font-semibold text-slate-900">
                  {tier.title}
                </h3>
                <span className="text-xs text-muted-foreground">
                  {tier.hotels.length}
                </span>
                <p className="w-full text-xs text-muted-foreground">
                  {tier.hint}
                </p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                {tier.hotels.map(renderCard)}
              </div>
            </section>
          ))}
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {options.map(renderCard)}
        </div>
      )}
    </SectionCard>
  )
}
