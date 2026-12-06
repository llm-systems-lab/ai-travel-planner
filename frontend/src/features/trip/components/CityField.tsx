import { useFormContext } from 'react-hook-form'

import { FormField, FormItem, FormLabel, FormMessage } from '@/components/ui/form'

import { cityLabel } from '../schema'
import type { TripFormValues } from '../schema'

import CityAutocomplete from './CityAutocomplete'

type CityFieldName = 'origin' | 'destination'

const CITY_FIELD: Record<CityFieldName, 'origin_city' | 'destination_city'> = {
  origin: 'origin_city',
  destination: 'destination_city',
}

/**
 * Form-bound city autocomplete field.
 *
 * The visible text field keeps the `origin`/`destination` string used by the
 * API contract, while the chosen city (name/country/coordinates) is stored in
 * the sibling `*_city` field. Editing the text clears that selection, so the
 * form can only be submitted with cities picked from the suggestions.
 */
export default function CityField({
  name,
  label,
  placeholder,
}: {
  name: CityFieldName
  label: string
  placeholder: string
}) {
  const { control, setValue, watch } = useFormContext<TripFormValues>()
  const cityField = CITY_FIELD[name]
  const selected = watch(cityField)
  const inputId = `${name}-city`

  return (
    <FormField
      control={control}
      name={name}
      render={({ field, fieldState }) => (
        <FormItem>
          <FormLabel htmlFor={inputId}>{label}</FormLabel>
          <CityAutocomplete
            id={inputId}
            value={field.value}
            placeholder={placeholder}
            invalid={Boolean(fieldState.error)}
            onChangeText={(text) => {
              // Editing the text invalidates a previously chosen city.
              if (selected) setValue(cityField, null, { shouldDirty: true })
              field.onChange(text)
            }}
            onSelect={(city) => {
              // Store the selection before updating the text so validation of
              // the text field sees a valid city.
              setValue(cityField, city, { shouldDirty: true })
              field.onChange(cityLabel(city))
            }}
          />
          <FormMessage />
        </FormItem>
      )}
    />
  )
}
