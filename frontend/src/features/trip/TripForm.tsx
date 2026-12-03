import { zodResolver } from '@hookform/resolvers/zod'
import { addDays, format, parseISO, startOfDay } from 'date-fns'
import {
  ArrowRight,
  Baby,
  BedDouble,
  Calendar as CalendarIcon,
  Car,
  Coins,
  Loader2,
  MapPin,
  Minus,
  Pencil,
  Plus,
  ShieldCheck,
  Sparkles,
  Users,
  Wallet,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useState } from 'react'
import type { ComponentProps, ReactNode } from 'react'
import { Controller, useFieldArray, useForm } from 'react-hook-form'

import {
  ApiError,
  ApiNetworkError,
  ApiTimeoutError,
  ApiValidationError,
} from '../../api/client'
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
  useFormField,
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
import TripError from '../results/TripError'
import TripResults from '../results/TripResults'

import TripLoading from './TripLoading'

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

function describeFatalError(error: unknown): { message: string; detail: string } {
  if (error instanceof ApiNetworkError) {
    return {
      message:
        "We couldn't reach the planning service. Please check your connection and try again.",
      detail: error.message,
    }
  }
  if (error instanceof ApiTimeoutError) {
    return {
      message: 'The planning service took too long to respond. Please try again.',
      detail: error.message,
    }
  }
  if (error instanceof ApiError) {
    return {
      message: 'Something went wrong while planning your trip. Please try again.',
      detail: error.message,
    }
  }
  return {
    message: 'Something went wrong while planning your trip. Please try again.',
    detail: String(error),
  }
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
    <section className={first ? '' : 'mt-5 border-t border-border pt-5'}>
      <div className="mb-4 flex items-center gap-3">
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
        className="w-[var(--radix-popover-trigger-width)] p-0"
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

function IconInput({
  icon: Icon,
  className,
  ref,
  ...props
}: ComponentProps<typeof Input> & { icon: LucideIcon }) {
  const { error } = useFormField()
  return (
    <div
      className={`flex h-11 flex-1 items-center gap-2 rounded-lg border bg-transparent px-3 transition-colors focus-within:ring-3 focus-within:ring-ring/50 ${
        error
          ? 'border-destructive focus-within:border-destructive focus-within:ring-destructive/20'
          : 'border-input focus-within:border-ring'
      }`}
    >
      <Icon className="size-4 shrink-0 text-muted-foreground" />
      <Input
        ref={ref}
        className={`h-auto w-full border-0 bg-transparent px-0 py-0 text-sm shadow-none focus-visible:border-0 focus-visible:ring-0 aria-invalid:ring-0 ${className ?? ''}`}
        {...props}
      />
    </div>
  )
}

function IconTextarea({
  icon: Icon,
  className,
  ref,
  ...props
}: ComponentProps<typeof Textarea> & { icon: LucideIcon }) {
  return (
    <div className="relative flex">
      <span className="pointer-events-none absolute left-3 top-3">
        <Icon className="size-4 text-muted-foreground" />
      </span>
      <Textarea
        ref={ref}
        className={`min-h-24 pl-9 ${className ?? ''}`}
        {...props}
      />
    </div>
  )
}

function Counter({
  icon: Icon,
  value,
  onDecrease,
  onIncrease,
  decreaseDisabled = false,
  decreaseLabel,
  increaseLabel,
}: {
  icon: LucideIcon
  value: number
  onDecrease: () => void
  onIncrease: () => void
  decreaseDisabled?: boolean
  decreaseLabel: string
  increaseLabel: string
}) {
  return (
    <div className="flex h-11 items-stretch rounded-lg border border-input bg-transparent">
      <div className="flex flex-1 items-center gap-2 px-3">
        <Icon className="size-4 shrink-0 text-muted-foreground" />
        <span className="text-sm font-medium text-foreground">{value}</span>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={decreaseLabel}
        disabled={decreaseDisabled}
        onClick={onDecrease}
        className="h-full rounded-none border-l border-input"
      >
        <Minus className="size-4" />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={increaseLabel}
        onClick={onIncrease}
        className="h-full rounded-none rounded-r-lg border-l border-input"
      >
        <Plus className="size-4" />
      </Button>
    </div>
  )
}

function TripForm() {
  const form = useForm<TripFormValues>({
    resolver: zodResolver(tripFormSchema),
    defaultValues: EMPTY_TRIP_FORM,
    mode: 'onTouched',
  })
  const { control, clearErrors, handleSubmit, formState } = form
  const { fields, append, remove } = useFieldArray({
    control,
    name: 'children_ages',
  })
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [result, setResult] = useState<TravelPlan | null>(null)
  const [fatalError, setFatalError] = useState<{ message: string } | null>(null)
  const isSubmitting = formState.isSubmitting

  // Date pickers: no past dates, and departure/return stay correctly ordered.
  const departureValue = form.watch('departure_date')
  const returnValue = form.watch('return_date')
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

  async function onSubmit(values: TripFormValues) {
    if (isSubmitting) return
    setSubmitError(null)
    setFatalError(null)
    setResult(null)
    try {
      const plan = await createTrip(toTravelRequest(values))
      setResult(plan)
    } catch (error) {
      if (error instanceof ApiValidationError) {
        setSubmitError(describeError(error))
      } else {
        const fatal = describeFatalError(error)
        console.error('Trip planning failed:', fatal.detail)
        setFatalError({ message: fatal.message })
      }
    }
  }

  const showLoading = isSubmitting

  if (result) {
    return <TripResults plan={result} onPlanAnother={() => setResult(null)} />
  }

  if (fatalError) {
    return (
      <TripError
        message={fatalError.message}
        onRetry={() => setFatalError(null)}
      />
    )
  }

  return (
    <Form {...form}>
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <Card className="flex flex-col gap-0 rounded-3xl border-0 bg-white/95 p-5 shadow-2xl shadow-slate-900/10 ring-1 ring-slate-200/70 backdrop-blur sm:p-6 lg:p-8">
          <Section number={1} title="Trip Details" first>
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
              <Controller
                control={control}
                name="departure_date"
                render={({ field, fieldState }) => (
                  <div className="grid gap-2">
                    <Label
                      htmlFor="departure_date"
                      className={fieldState.error ? 'text-destructive' : undefined}
                    >
                      Departure Date
                    </Label>
                    <DatePicker
                      id="departure_date"
                      value={field.value}
                      invalid={Boolean(fieldState.error)}
                      placeholder="Select date"
                      disabled={departureDisabled}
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
              <Controller
                control={control}
                name="return_date"
                render={({ field, fieldState }) => (
                  <div className="grid gap-2">
                    <Label
                      htmlFor="return_date"
                      className={fieldState.error ? 'text-destructive' : undefined}
                    >
                      Return Date
                    </Label>
                    <DatePicker
                      id="return_date"
                      value={field.value}
                      invalid={Boolean(fieldState.error)}
                      placeholder="Select date"
                      disabled={returnDisabled}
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
          </Section>

          <Section number={2} title="Travelers & Budget">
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
                <span className="text-sm leading-none font-medium">
                  Children
                </span>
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
                      Total Budget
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
              <FormField
                control={control}
                name="currency"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Currency</FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger
                          aria-label="Currency"
                          className="h-11! w-full"
                        >
                          <Coins className="size-4 text-muted-foreground" />
                          <SelectValue className="flex-1" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent position="popper">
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

            {fields.length > 0 ? (
              <div className="mt-4 grid gap-2">
                <span className="text-sm leading-none font-medium">
                  Children&apos;s ages
                </span>
                <div className="flex flex-wrap gap-3">
                  {fields.map((item, index) => (
                    <div key={item.id} className="grid w-28 gap-1">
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
                                  showError
                                    ? 'text-destructive'
                                    : 'text-muted-foreground'
                                }`}
                              >
                                Child {index + 1}
                              </span>
                              <Select
                                value={field.value}
                                onValueChange={field.onChange}
                              >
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
                  ))}
                </div>
              </div>
            ) : null}
          </Section>

          <Section number={3} title="Preferences">
            <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div className="grid gap-2">
                <span className="text-sm leading-none font-medium">
                  Travel Pace
                </span>
                <Controller
                  control={control}
                  name="travel_pace"
                  render={({ field }) => (
                    <div className="flex gap-2">
                      {TRAVEL_PACE_OPTIONS.map(({ value, label, icon: Icon }) => {
                        const selected = field.value === value
                        return (
                          <Button
                            key={value}
                            type="button"
                            variant={selected ? 'default' : 'outline'}
                            aria-pressed={selected}
                            onClick={() => field.onChange(value)}
                            className="h-11 min-w-0 flex-1 px-2"
                          >
                            <Icon className="size-4 shrink-0" />
                            <span className="truncate">{label}</span>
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
                    <FormLabel>Hotel Preferences</FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger
                          aria-label="Hotel preferences"
                          className="h-11! w-full"
                        >
                          <BedDouble className="size-4 text-muted-foreground" />
                          <SelectValue className="flex-1" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent position="popper">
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
                    <FormLabel>Transport Preferences</FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger
                          aria-label="Transport preferences"
                          className="h-11! w-full"
                        >
                          <Car className="size-4 text-muted-foreground" />
                          <SelectValue className="flex-1" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent position="popper">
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
          </Section>

          {submitError ? (
            <p className="mt-6 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {submitError}
            </p>
          ) : null}

          {isSubmitting ? (
            <p className="mt-4 text-xs text-muted-foreground">
              The agent is researching flights, hotels and places. This can take a
              minute or more, especially if the backend is starting up.
            </p>
          ) : null}

          <div className="mt-6 flex flex-col gap-4 border-t border-border pt-5 sm:flex-row sm:items-center sm:justify-between">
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
        {showLoading ? (
          <TripLoading request={toTravelRequest(form.getValues())} />
        ) : null}
      </form>
    </Form>
  )
}

export default TripForm