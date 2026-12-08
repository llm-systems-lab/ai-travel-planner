import { Send } from 'lucide-react'
import { useFormContext } from 'react-hook-form'

import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'

import type { TripFormValues } from '../schema'

import FieldSection from './FieldSection'
import IconInput from './IconInput'

/** Section 5: optionally deliver the finished plan to a Telegram chat. */
export default function NotificationsSection() {
  const { control } = useFormContext<TripFormValues>()

  return (
    <FieldSection number={5} title="Notifications">
      <FormField
        control={control}
        name="telegram_chat_id"
        render={({ field }) => (
          <FormItem className="max-w-sm">
            <FormLabel>Telegram chat ID (optional)</FormLabel>
            <FormControl>
              <IconInput
                icon={Send}
                placeholder="e.g. 123456789"
                autoComplete="off"
                {...field}
              />
            </FormControl>
            <FormMessage />
            <p className="text-xs text-muted-foreground">
              Enter your Telegram chat ID to also receive the finished plan as a
              Telegram message. Leave blank to skip.
            </p>
          </FormItem>
        )}
      />
    </FieldSection>
  )
}
