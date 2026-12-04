import { addDays, parseISO, startOfDay } from 'date-fns'
import { MapPin } from 'lucide-react'
import type { ComponentProps } from 'react'
import { useFormContext } from 'react-hook-form'

import { Calendar } from '@/components/ui/calendar'
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'

import type { TripFormValues } from '../schema'

import DateField from './DateField'
import FieldSection from './FieldSection'
import IconInput from './IconInput'

/** Section 1: origin, destination and travel dates. */
export default function TripDetailsSection() {
  const { control, watch } = useFormContext<TripFormValues>()

  const departureValue = watch('departure_date')
  const returnValue = watch('return_date')
  const today = startOfDay(new Date())
  const parsedDeparture = departureValue ? parseISO(departureValue) : null
  const parsedReturn = returnValue ? parseISO(returnValue) : null
  const departureDisabled: ComponentProps<typeof Calendar>['disabled'] = [
    { before: today },
    ...(parsedReturn ? [{ after: addDays(parsedReturn, -1) }] : []),
  ]
  const returnDisabled: ComponentProps<typeof Calendar>['disabled'] = [
    { before: parsedDeparture ? addDays(parsedDeparture, 1) : today },
  ]

  return (
    <FieldSection number={1} title="Trip Details" first>
      <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <FormField
          control={control}
          name="origin"
          render={({ field }) => (
            <FormItem>
              <FormLabel>From</FormLabel>
              <FormControl>
                <IconInput
                  icon={MapPin}
                  placeholder="e.g. Warsaw"
                  autoComplete="off"
                  {...field}
                />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={control}
          name="destination"
          render={({ field }) => (
            <FormItem>
              <FormLabel>To</FormLabel>
              <FormControl>
                <IconInput
                  icon={MapPin}
                  placeholder="e.g. Rome"
                  autoComplete="off"
                  {...field}
                />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <DateField
          name="departure_date"
          label="Departure Date"
          disabled={departureDisabled}
        />
        <DateField
          name="return_date"
          label="Return Date"
          disabled={returnDisabled}
        />
      </div>
    </FieldSection>
  )
}
