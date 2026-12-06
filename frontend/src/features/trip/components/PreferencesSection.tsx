import { BedDouble, Car } from 'lucide-react'
import { Controller, useFormContext } from 'react-hook-form'

import { Button } from '@/components/ui/button'

import {
  HOTEL_PREFERENCE_OPTIONS,
  TRANSPORT_PREFERENCE_OPTIONS,
  TRAVEL_PACE_OPTIONS,
} from '../options'
import type { TripFormValues } from '../schema'

import FieldSection from './FieldSection'
import LabeledSelect from './LabeledSelect'

/** Section 3: travel pace and hotel/transport preferences. */
export default function PreferencesSection() {
  const { control } = useFormContext<TripFormValues>()

  return (
    <FieldSection number={3} title="Preferences">
      <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="grid gap-2">
          <span className="text-sm leading-none font-medium">Travel Pace</span>
          <Controller
            control={control}
            name="travel_pace"
            render={({ field }) => (
              <div className="flex flex-col gap-2 sm:flex-row">
                {TRAVEL_PACE_OPTIONS.map(({ value, label, icon: Icon }) => {
                  const selected = field.value === value
                  return (
                    <Button
                      key={value}
                      type="button"
                      variant={selected ? 'default' : 'outline'}
                      aria-pressed={selected}
                      onClick={() => field.onChange(value)}
                      className="h-11 min-w-0 px-2 sm:flex-1"
                    >
                      <Icon className="size-4 shrink-0" />
                      <span className="truncate">{label}</span>
                    </Button>
                  )
                })}
              </div>
            )}
          />
        </div>

        <LabeledSelect
          name="hotel_preferences"
          label="Hotel Preferences"
          icon={BedDouble}
          ariaLabel="Hotel preferences"
          options={HOTEL_PREFERENCE_OPTIONS}
        />

        <LabeledSelect
          name="transport_preferences"
          label="Transport Preferences"
          icon={Car}
          ariaLabel="Transport preferences"
          options={TRANSPORT_PREFERENCE_OPTIONS}
        />
      </div>
    </FieldSection>
  )
}
