import { Pencil } from 'lucide-react'
import { useFormContext } from 'react-hook-form'

import { FormControl, FormField, FormItem, FormMessage } from '@/components/ui/form'

import type { TripFormValues } from '../schema'

import FieldSection from './FieldSection'
import IconTextarea from './IconTextarea'

/** Section 4: free-text additional notes. */
export default function AdditionalNotesSection() {
  const { control } = useFormContext<TripFormValues>()

  return (
    <FieldSection number={4} title="Additional Notes">
      <FormField
        control={control}
        name="additional_notes"
        render={({ field }) => (
          <FormItem>
            <FormControl>
              <IconTextarea
                icon={Pencil}
                rows={3}
                placeholder="Any special requests? (e.g. nearby attractions, dietary preferences…)"
                {...field}
              />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
    </FieldSection>
  )
}
