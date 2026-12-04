import { format, parseISO } from 'date-fns'
import { Calendar as CalendarIcon } from 'lucide-react'
import { useState } from 'react'
import type { ComponentProps } from 'react'

import { Button } from '@/components/ui/button'
import { Calendar } from '@/components/ui/calendar'
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'

/** Button that opens a calendar popover and reports the chosen date as `yyyy-MM-dd`. */
export default function DatePicker({
  id,
  value,
  invalid,
  placeholder,
  disabled,
  onChange,
}: {
  id: string
  value: string
  invalid: boolean
  placeholder: string
  disabled?: ComponentProps<typeof Calendar>['disabled']
  onChange: (value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const selected = value ? parseISO(value) : undefined

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          id={id}
          aria-invalid={invalid}
          className="h-11 w-full justify-start gap-2 font-normal"
        >
          <CalendarIcon className="size-4 text-muted-foreground" />
          {selected ? (
            format(selected, 'MMM d, yyyy')
          ) : (
            <span className="text-muted-foreground">{placeholder}</span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        className="w-(--radix-popover-trigger-width) p-0"
        align="start"
      >
        <Calendar
          mode="single"
          selected={selected}
          disabled={disabled}
          className="w-full"
          onSelect={(date) => {
            if (date) {
              onChange(format(date, 'yyyy-MM-dd'))
              setOpen(false)
            }
          }}
        />
      </PopoverContent>
    </Popover>
  )
}
