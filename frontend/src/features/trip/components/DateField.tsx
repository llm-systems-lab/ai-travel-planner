import type { ComponentProps } from 'react'
import { Controller, useFormContext } from 'react-hook-form'

import { Calendar } from '@/components/ui/calendar'
import { Label } from '@/components/ui/label'

import type { TripFormValues } from '../schema'

import DatePicker from './DatePicker'

type DateFieldName = 'departure_date' | 'return_date'

/** Form-bound date field: label, calendar popover and inline validation message. */
export default function DateField({
  name,
  label,
  disabled,
}: {
  name: DateFieldName
  label: string
  disabled?: ComponentProps<typeof Calendar>['disabled']
}) {
  const { control } = useFormContext<TripFormValues>()

  return (
    <Controller
      control={control}
      name={name}
      render={({ field, fieldState }) => (
        <div className="grid gap-2">
          <Label
            htmlFor={name}
            className={fieldState.error ? 'text-destructive' : undefined}
          >
            {label}
          </Label>
          <DatePicker
            id={name}
            value={field.value}
            invalid={Boolean(fieldState.error)}
            placeholder="Select date"
            disabled={disabled}
            onChange={field.onChange}
          />
          {fieldState.error?.message ? (
            <p className="text-sm text-destructive">
              {fieldState.error.message}
            </p>
          ) : null}
        </div>
      )}
    />
  )
}
