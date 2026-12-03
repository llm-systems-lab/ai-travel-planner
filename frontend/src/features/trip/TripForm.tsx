import { zodResolver } from '@hookform/resolvers/zod'
import { format, parseISO } from 'date-fns'
import {
  ArrowRight,
  Baby,
  BedDouble,
  Calendar as CalendarIcon,
  Car,
  Loader2,
  MapPin,
  Minus,
  Plus,
  ShieldCheck,
  Sparkles,
  Users,
  Wallet,
  X,
} from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { Controller, useFieldArray, useForm } from 'react-hook-form'

import { ApiError, ApiValidationError } from '../../api/client'
import { createTrip } from '../../api/trips'
import type { TravelPlan } from '../../types/api'

import { Button } from '@/components/ui/button'
import { Calendar } from '@/components/ui/calendar'
import { Card } from '@/components/ui/card'
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'

import {
  CURRENCY_OPTIONS,
  HOTEL_PREFERENCE_OPTIONS,
  TRAVEL_PACE_OPTIONS,
  TRANSPORT_PREFERENCE_OPTIONS,
} from './options'
import { EMPTY_TRIP_FORM, toTravelRequest, tripFormSchema } from './schema'
import type { TripFormValues } from './schema'

const CHILD_AGES = Array.from({ length: 18 }, (_, age) => String(age))

function describeError(error: unknown): string {
  if (error instanceof ApiValidationError) {
    const issues = error.issues
      .map((issue) => `${issue.loc.slice(1).join('.') || 'request'}: ${issue.msg}`)
      .join('; ')
    return `The server rejected the request: ${issues}`
  }
  if (error instanceof ApiError) return error.message
  return 'Something went wrong while generating the trip plan.'
}

function describePlan(plan: TravelPlan): string {
  return (
    'Trip plan generated successfully: ' +
    `${plan.flight_options.length} flight option(s), ` +
    `${plan.hotel_options.length} hotel option(s), ` +
    `${plan.itinerary.length} itinerary day(s). ` +
    'Detailed results will be added in a later phase.'
  )
}

function Section({
  number,
  title,
  first = false,
  children,
}: {
  number: number
  title: string
  first?: boolean
  children: ReactNode
}) {
  return (
    <section className={first ? '' : 'mt-8 border-t border-border pt-8'}>
      <div className="mb-5 flex items-center gap-3">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">
          {number}
        </span>
        <h2 className="text-lg font-semibold text-foreground">{title}</h2>
      </div>
      {children}
    </section>
  )
}

function DatePicker({
  id,
  value,
  invalid,
  placeholder,
  onChange,
}: {
  id: string
  value: string
  invalid: boolean
  placeholder: string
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
      <PopoverContent className="w-auto p-0" align="start">
        <Calendar
          mode="single"
          selected={selected}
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

function TripForm() {
  const form = useForm<TripFormValues>({
    resolver: zodResolver(tripFormSchema),
    defaultValues: EMPTY_TRIP_FORM,
    mode: 'onTouched',
  })
  const { control, handleSubmit, formState } = form
  const { fields, append, remove } = useFieldArray({
    control,
    name: 'children_ages',
  })
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [resultSummary, setResultSummary] = useState<string | null>(null)
  const isSubmitting = formState.isSubmitting

  async function onSubmit(values: TripFormValues) {
    if (isSubmitting) return
    setSubmitError(null)
    setResultSummary(null)
    try {
      const plan = await createTrip(toTravelRequest(values))
      setResultSummary(describePlan(plan))
    } catch (error) {
      setSubmitError(describeError(error))
    }
  }

  return (
    <Form {...form}>
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <Card className="rounded-3xl border-0 bg-white/95 p-6 shadow-2xl shadow-slate-900/10 ring-1 ring-slate-200/70 backdrop-blur sm:p-8 lg:p-10">
          <Section number={1} title="Trip Details" first>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-12">
              <div className="lg:col-span-4">
                <FormField
                  control={control}
                  name="origin"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel className="text-sm font-semibold text-foreground">
                        <MapPin className="size-4 text-blue-600" />
                        From
                      </FormLabel>
                      <FormControl>
                        <Input
                          placeholder="e.g. Warsaw"
                          autoComplete="off"
                          className="h-12 text-base"
                          {...field}
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
              <div className="lg:col-span-4">
                <FormField
                  control={control}
                  name="destination"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel className="text-sm font-semibold text-foreground">
                        <MapPin className="size-4 text-blue-600" />
                        To
                      </FormLabel>
                      <FormControl>
                        <Input
                          placeholder="e.g. Rome"
                          autoComplete="off"
                          className="h-12 text-base"
                          {...field}
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
              <div className="lg:col-span-2">
                <Controller
                  control={control}
                  name="departure_date"
                  render={({ field, fieldState }) => (
                    <div className="grid gap-2">
                      <Label htmlFor="departure_date">Departure Date</Label>
                      <DatePicker
                        id="departure_date"
                        value={field.value}
                        invalid={Boolean(fieldState.error)}
                        placeholder="Select date"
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
              </div>
              <div className="lg:col-span-2">
                <Controller
                  control={control}
                  name="return_date"
                  render={({ field, fieldState }) => (
                    <div className="grid gap-2">
                      <Label htmlFor="return_date">Return Date</Label>
                      <DatePicker
                        id="return_date"
                        value={field.value}
                        invalid={Boolean(fieldState.error)}
                        placeholder="Select date"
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
              </div>
            </div>
          </Section>

          <Section number={2} title="Travelers & Budget">
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
              <div>
                <Label htmlFor="adults">Adults</Label>
                <Controller
                  control={control}
                  name="adults"
                  render={({ field }) => (
                    <div className="mt-2 flex h-11 items-stretch rounded-lg border border-input bg-transparent">
                      <div className="flex flex-1 items-center gap-2 px-3">
                        <Users className="size-4 text-muted-foreground" />
                        <span
                          id="adults"
                          className="text-sm font-medium text-foreground"
                        >
                          {field.value}
                        </span>
                      </div>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label="Decrease adults"
                        disabled={field.value <= 1}
                        onClick={() => field.onChange(Math.max(1, field.value - 1))}
                        className="h-full rounded-none border-l border-input"
                      >
                        <Minus className="size-4" />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label="Increase adults"
                        onClick={() => field.onChange(field.value + 1)}
                        className="h-full rounded-none rounded-r-lg border-l border-input"
                      >
                        <Plus className="size-4" />
                      </Button>
                    </div>
                  )}
                />
                {formState.errors.adults?.message ? (
                  <p className="mt-2 text-sm text-destructive">
                    {formState.errors.adults.message}
                  </p>
                ) : null}
              </div>

              <div>
                <span className="flex items-center gap-2 text-sm leading-none font-medium">
                  <Baby className="size-4 text-muted-foreground" />
                  Children
                </span>
                <div className="mt-2 flex flex-col gap-2">
                  {fields.length === 0 ? (
                    <p className="rounded-lg border border-dashed border-input px-3 py-2.5 text-xs text-muted-foreground">
                      No children added.
                    </p>
                  ) : null}
                  {fields.map((item, index) => (
                    <Controller
                      key={item.id}
                      control={control}
                      name={`children_ages.${index}.age`}
                      render={({ field, fieldState }) => (
                        <div className="flex items-start gap-2">
                          <div className="grid flex-1 gap-1">
                            <Select
                              value={field.value}
                              onValueChange={field.onChange}
                            >
                              <SelectTrigger
                                aria-label={`Child ${index + 1} age`}
                                aria-invalid={Boolean(fieldState.error)}
                                className="h-11 w-full"
                              >
                                <SelectValue placeholder="Select age (0–17)" />
                              </SelectTrigger>
                              <SelectContent>
                                {CHILD_AGES.map((age) => (
                                  <SelectItem key={age} value={age}>
                                    {age} years old
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                            {fieldState.error?.message ? (
                              <p className="text-sm text-destructive">
                                {fieldState.error.message}
                              </p>
                            ) : null}
                          </div>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            aria-label={`Remove child ${index + 1}`}
                            onClick={() => remove(index)}
                            className="h-11 w-11 shrink-0 text-muted-foreground hover:text-destructive"
                          >
                            <X className="size-4" />
                          </Button>
                        </div>
                      )}
                    />
                  ))}
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => append({ age: '' })}
                    className="h-10 self-start"
                  >
                    <Plus className="size-4" />
                    Add child age
                  </Button>
                  <p className="text-xs text-muted-foreground">
                    Each child needs an age between 0 and 17.
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_7rem]">
                <FormField
                  control={control}
                  name="total_budget"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        <Wallet className="size-4 text-muted-foreground" />
                        Total Budget
                        <span className="font-normal text-muted-foreground">
                          (optional)
                        </span>
                      </FormLabel>
                      <FormControl>
                        <Input
                          type="number"
                          min={0}
                          step="any"
                          placeholder="e.g. 1500"
                          className="h-11"
                          {...field}
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={control}
                  name="currency"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Currency</FormLabel>
                      <Select
                        value={field.value}
                        onValueChange={field.onChange}
                      >
                        <FormControl>
                          <SelectTrigger
                            aria-label="Currency"
                            className="h-11 w-full"
                          >
                            <SelectValue />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          {CURRENCY_OPTIONS.map((currency) => (
                            <SelectItem key={currency} value={currency}>
                              {currency}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
            </div>
          </Section>

          <Section number={3} title="Preferences">
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
              <div>
                <span className="text-sm leading-none font-medium">Travel Pace</span>
                <Controller
                  control={control}
                  name="travel_pace"
                  render={({ field }) => (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {TRAVEL_PACE_OPTIONS.map(({ value, label, icon: Icon }) => {
                        const selected = field.value === value
                        return (
                          <Button
                            key={value}
                            type="button"
                            variant={selected ? 'default' : 'outline'}
                            aria-pressed={selected}
                            onClick={() => field.onChange(value)}
                            className="h-10"
                          >
                            <Icon className="size-4" />
                            {label}
                          </Button>
                        )
                      })}
                    </div>
                  )}
                />
              </div>

              <FormField
                control={control}
                name="hotel_preferences"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>
                      <BedDouble className="size-4 text-muted-foreground" />
                      Hotel Preferences
                    </FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger
                          aria-label="Hotel preferences"
                          className="h-11 w-full"
                        >
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        {HOTEL_PREFERENCE_OPTIONS.map((option) => (
                          <SelectItem key={option.value} value={option.value}>
                            {option.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </FormItem>
                )}
              />

              <FormField
                control={control}
                name="transport_preferences"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>
                      <Car className="size-4 text-muted-foreground" />
                      Transport Preferences
                    </FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger
                          aria-label="Transport preferences"
                          className="h-11 w-full"
                        >
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        {TRANSPORT_PREFERENCE_OPTIONS.map((option) => (
                          <SelectItem key={option.value} value={option.value}>
                            {option.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </FormItem>
                )}
              />
            </div>
          </Section>

          <Section number={4} title="Additional Notes">
            <FormField
              control={control}
              name="additional_notes"
              render={({ field }) => (
                <FormItem>
                  <FormControl>
                    <Textarea
                      rows={3}
                      placeholder="Any special requests? (e.g. nearby attractions, dietary preferences…)"
                      className="min-h-24"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
          </Section>

          {submitError ? (
            <p className="mt-6 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {submitError}
            </p>
          ) : null}

          {resultSummary ? (
            <p className="mt-6 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
              {resultSummary}
            </p>
          ) : null}

          {isSubmitting ? (
            <p className="mt-4 text-xs text-muted-foreground">
              The agent is researching flights, hotels and places. This can take a
              minute or more, especially if the backend is starting up.
            </p>
          ) : null}

          <div className="mt-8 flex flex-col gap-4 border-t border-border pt-6 sm:flex-row sm:items-center sm:justify-between">
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <ShieldCheck className="size-4 shrink-0 text-emerald-600" />
              Your data is secure and will only be used to create your travel plan.
            </p>
            <Button
              type="submit"
              size="lg"
              disabled={isSubmitting}
              className="h-11 px-6 text-base shadow-lg shadow-primary/25"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="size-4 animate-spin" />
                  Planning your trip…
                </>
              ) : (
                <>
                  <Sparkles className="size-4" />
                  Generate Travel Plan
                  <ArrowRight className="size-4" />
                </>
              )}
            </Button>
          </div>
        </Card>
      </form>
    </Form>
  )
}

export default TripForm