import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { useFormContext } from 'react-hook-form'

import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import type { TripFormValues } from '../schema'

export interface SelectOption {
  value: string
  label: string
}

type SelectFieldName =
  | 'currency'
  | 'hotel_preferences'
  | 'transport_preferences'

/** Reusable labeled select bound to a form field via context. */
export default function LabeledSelect({
  name,
  label,
  icon: Icon,
  ariaLabel,
  options,
  placeholder,
  showMessage = false,
}: {
  name: SelectFieldName
  label: ReactNode
  icon: LucideIcon
  ariaLabel: string
  options: SelectOption[]
  placeholder?: string
  showMessage?: boolean
}) {
  const { control } = useFormContext<TripFormValues>()

  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <Select value={field.value} onValueChange={field.onChange}>
            <FormControl>
              <SelectTrigger aria-label={ariaLabel} className="h-11! w-full">
                <Icon className="size-4 text-muted-foreground" />
                <SelectValue className="flex-1" placeholder={placeholder} />
              </SelectTrigger>
            </FormControl>
            <SelectContent position="popper">
              {options.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {showMessage ? <FormMessage /> : null}
        </FormItem>
      )}
    />
  )
}
