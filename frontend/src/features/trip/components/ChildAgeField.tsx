import { Controller, useFormContext } from 'react-hook-form'

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import type { TripFormValues } from '../schema'

const CHILD_AGES = Array.from({ length: 18 }, (_, age) => String(age))

/** One child's age select, bound to `children_ages[<index>].age`. */
export default function ChildAgeField({ index }: { index: number }) {
  const { control, formState } = useFormContext<TripFormValues>()

  return (
    <div className="grid w-28 gap-1">
      <Controller
        control={control}
        name={`children_ages.${index}.age`}
        render={({ field, fieldState }) => {
          const showError =
            (fieldState.isTouched || formState.isSubmitted) &&
            Boolean(fieldState.error)
          return (
            <>
              <span
                className={`text-xs font-medium ${
                  showError ? 'text-destructive' : 'text-muted-foreground'
                }`}
              >
                Child {index + 1}
              </span>
              <Select value={field.value} onValueChange={field.onChange}>
                <SelectTrigger
                  aria-label={`Child ${index + 1} age`}
                  aria-invalid={showError}
                  className="h-11! w-full"
                >
                  <SelectValue placeholder="Age" />
                </SelectTrigger>
                <SelectContent position="popper">
                  {CHILD_AGES.map((age) => (
                    <SelectItem key={age} value={age}>
                      {age}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {showError ? (
                <p className="text-xs text-destructive">
                  {fieldState.error?.message}
                </p>
              ) : null}
            </>
          )
        }}
      />
    </div>
  )
}
