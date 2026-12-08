import { Baby, Coins, Users, Wallet } from 'lucide-react'
import { Controller, useFieldArray, useFormContext } from 'react-hook-form'

import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'

import { CURRENCY_OPTIONS } from '../options'
import type { TripFormValues } from '../schema'

import ChildAgeField from './ChildAgeField'
import Counter from './Counter'
import FieldSection from './FieldSection'
import IconInput from './IconInput'
import LabeledSelect from './LabeledSelect'

/** Section 2: travelers, budget, currency and children's ages. */
export default function TravelersBudgetSection() {
  const { control, formState, clearErrors } = useFormContext<TripFormValues>()
  const { fields, append, remove } = useFieldArray({
    control,
    name: 'children_ages',
  })

  return (
    <FieldSection number={2} title="Travelers & Budget">
      <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="grid gap-2">
          <span
            className={`text-sm leading-none font-medium ${
              formState.errors.adults ? 'text-destructive' : ''
            }`}
          >
            Adults
          </span>
          <Controller
            control={control}
            name="adults"
            render={({ field }) => (
              <Counter
                icon={Users}
                value={field.value}
                onDecrease={() =>
                  field.onChange(Math.max(1, field.value - 1))
                }
                onIncrease={() => field.onChange(field.value + 1)}
                decreaseDisabled={field.value <= 1}
                decreaseLabel="Decrease adults"
                increaseLabel="Increase adults"
              />
            )}
          />
          {formState.errors.adults?.message ? (
            <p className="text-sm text-destructive">
              {formState.errors.adults.message}
            </p>
          ) : null}
        </div>

        <div className="grid gap-2">
          <span className="text-sm leading-none font-medium">Children</span>
          <Counter
            icon={Baby}
            value={fields.length}
            onDecrease={() => remove(fields.length - 1)}
            onIncrease={() => {
              const index = fields.length
              append({ age: '' })
              clearErrors(`children_ages.${index}.age`)
            }}
            decreaseDisabled={fields.length === 0}
            decreaseLabel="Remove child"
            increaseLabel="Add child"
          />
        </div>

        <FormField
          control={control}
          name="total_budget"
          render={({ field }) => (
            <FormItem>
              <FormLabel>
                Total Budget{' '}
                <span className="font-normal text-muted-foreground">
                  (optional)
                </span>
              </FormLabel>
              <FormControl>
                <IconInput
                  icon={Wallet}
                  type="number"
                  min={0}
                  step="any"
                  placeholder="e.g. 1500"
                  {...field}
                />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />

        <LabeledSelect
          name="currency"
          label="Currency"
          icon={Coins}
          ariaLabel="Currency"
          options={CURRENCY_OPTIONS.map((currency) => ({
            value: currency,
            label: currency,
          }))}
          showMessage
        />
      </div>

      {fields.length > 0 ? (
        <div className="mt-4 grid gap-2">
          <span className="text-sm leading-none font-medium">
            Children&apos;s ages
          </span>
          <div className="flex flex-wrap gap-3">
            {fields.map((item, index) => (
              <ChildAgeField key={item.id} index={index} />
            ))}
          </div>
        </div>
      ) : null}
    </FieldSection>
  )
}
