import { Loader2, MapPin } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import type { KeyboardEvent } from 'react'

import type { CitySuggestion } from '../../../types/api'
import { MIN_CITY_QUERY_LENGTH, useCitySearch } from '../useCitySearch'

import IconInput from './IconInput'

interface CityAutocompleteProps {
  id?: string
  value: string
  placeholder?: string
  invalid?: boolean
  /** Called on every keystroke; the parent clears the selected city here. */
  onChangeText: (text: string) => void
  /** Called when a suggestion is chosen (mouse or keyboard). */
  onSelect: (city: CitySuggestion) => void
}

/**
 * City/town autocomplete input backed by `GET /api/v1/places/cities`.
 *
 * Suggestions appear while typing (debounced in `useCitySearch`), with keyboard
 * navigation (arrows, Enter, Escape), mouse selection, a loading indicator and
 * explicit empty/error states. The Geoapify key stays on the backend; this
 * component only talks to the project's API client.
 */
export default function CityAutocomplete({
  id,
  value,
  placeholder,
  invalid,
  onChangeText,
  onSelect,
}: CityAutocompleteProps) {
  const [searchTerm, setSearchTerm] = useState('')
  const [open, setOpen] = useState(false)
  const [highlighted, setHighlighted] = useState(-1)
  const listboxId = useId()
  const { suggestions, loading, error } = useCitySearch(searchTerm)

  const canSearch = searchTerm.trim().length >= MIN_CITY_QUERY_LENGTH
  const showList = open && canSearch

  // Keep the highlight on a valid row whenever the suggestion list changes.
  useEffect(() => {
    setHighlighted(suggestions.length > 0 ? 0 : -1)
  }, [suggestions])

  function commit(city: CitySuggestion) {
    onSelect(city)
    setSearchTerm('')
    setOpen(false)
    setHighlighted(-1)
  }

  function handleInput(next: string) {
    setSearchTerm(next)
    setOpen(true)
    onChangeText(next)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      if (!open) {
        setOpen(true)
        return
      }
      setHighlighted((current) =>
        suggestions.length ? (current + 1) % suggestions.length : -1,
      )
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) {
        setOpen(true)
        return
      }
      setHighlighted((current) =>
        suggestions.length
          ? (current - 1 + suggestions.length) % suggestions.length
          : -1,
      )
    } else if (event.key === 'Enter') {
      if (open) {
        event.preventDefault()
        const city = suggestions[highlighted]
        if (city) commit(city)
      }
    } else if (event.key === 'Escape') {
      if (open) {
        event.preventDefault()
        setOpen(false)
        setHighlighted(-1)
      }
    } else if (event.key === 'Tab') {
      setOpen(false)
    }
  }

  return (
    <div className="relative">
      <IconInput
        id={id}
        icon={MapPin}
        value={value}
        placeholder={placeholder}
        autoComplete="off"
        role="combobox"
        aria-expanded={showList}
        aria-controls={showList ? listboxId : undefined}
        aria-autocomplete="list"
        aria-activedescendant={
          showList && highlighted >= 0
            ? `${listboxId}-option-${highlighted}`
            : undefined
        }
        aria-invalid={invalid || undefined}
        onChange={(event) => handleInput(event.target.value)}
        onKeyDown={handleKeyDown}
        onFocus={() => setOpen(canSearch)}
        onBlur={() => setOpen(false)}
        trailing={
          loading ? (
            <Loader2
              aria-hidden="true"
              className="size-4 shrink-0 animate-spin text-muted-foreground"
            />
          ) : null
        }
      />

      {showList ? (
        <ul
          id={listboxId}
          role="listbox"
          className="absolute z-30 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-border bg-popover py-1 text-sm text-popover-foreground shadow-lg ring-1 ring-foreground/10"
        >
          {loading ? (
            <li
              role="presentation"
              className="flex items-center gap-2 px-3 py-2 text-muted-foreground"
            >
              <Loader2 className="size-4 animate-spin" aria-hidden="true" />
              Searching…
            </li>
          ) : error ? (
            <li role="presentation" className="px-3 py-2 text-destructive">
              {error}
            </li>
          ) : suggestions.length === 0 ? (
            <li role="presentation" className="px-3 py-2 text-muted-foreground">
              No cities found.
            </li>
          ) : (
            suggestions.map((city, index) => (
              <li
                key={`${city.name}-${city.country_code}-${city.latitude}-${city.longitude}`}
                id={`${listboxId}-option-${index}`}
                role="option"
                aria-selected={index === highlighted}
                className={`flex cursor-pointer items-baseline justify-between gap-3 px-3 py-2 ${
                  index === highlighted ? 'bg-accent text-accent-foreground' : ''
                }`}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setHighlighted(index)}
                onClick={() => commit(city)}
              >
                <span className="font-medium">{city.name}</span>
                <span className="text-xs text-muted-foreground">
                  {city.country}
                </span>
              </li>
            ))
          )}
        </ul>
      ) : null}
    </div>
  )
}
