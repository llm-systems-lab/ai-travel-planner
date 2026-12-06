import { useEffect, useRef, useState } from 'react'

import { CITY_SUGGESTION_LIMIT, fetchCitySuggestions } from '../../api/places'
import type { CitySuggestion } from '../../types/api'

/** Queries shorter than this are never sent to the backend. */
export const MIN_CITY_QUERY_LENGTH = 2

/** Debounce window between the last keystroke and the request. */
export const CITY_SEARCH_DEBOUNCE_MS = 350

export interface CitySearchState {
  suggestions: CitySuggestion[]
  loading: boolean
  error: string | null
}

const EMPTY_STATE: CitySearchState = {
  suggestions: [],
  loading: false,
  error: null,
}

const ERROR_MESSAGE = 'Could not load city suggestions. Please try again.'

/**
 * Debounced city autocomplete search.
 *
 * Only queries with at least `MIN_CITY_QUERY_LENGTH` characters reach the
 * backend, and results are cached per query so retyping the same term does not
 * issue another request. In-flight requests are aborted when the query changes,
 * and responses for outdated queries are ignored so late replies can never
 * overwrite newer ones.
 *
 * The function returns the current suggestions plus loading/error flags; it
 * never throws, so the caller can render a stable dropdown state.
 */
export function useCitySearch(
  searchTerm: string,
  {
    debounceMs = CITY_SEARCH_DEBOUNCE_MS,
    limit = CITY_SUGGESTION_LIMIT,
  }: { debounceMs?: number; limit?: number } = {},
): CitySearchState {
  const [state, setState] = useState<CitySearchState>(EMPTY_STATE)
  const requestSeqRef = useRef(0)
  const cacheRef = useRef(new Map<string, CitySuggestion[]>())

  useEffect(() => {
    const query = searchTerm.trim()
    if (query.length < MIN_CITY_QUERY_LENGTH) {
      requestSeqRef.current += 1
      setState(EMPTY_STATE)
      return
    }

    const cached = cacheRef.current.get(query)
    if (cached) {
      requestSeqRef.current += 1
      setState({ suggestions: cached, loading: false, error: null })
      return
    }

    setState((current) => ({ ...current, loading: true, error: null }))
    const requestSeq = ++requestSeqRef.current
    const controller = new AbortController()

    const timer = setTimeout(() => {
      fetchCitySuggestions(query, { limit, signal: controller.signal })
        .then((suggestions) => {
          if (requestSeq !== requestSeqRef.current) return
          cacheRef.current.set(query, suggestions)
          setState({ suggestions, loading: false, error: null })
        })
        .catch(() => {
          if (controller.signal.aborted || requestSeq !== requestSeqRef.current) {
            return
          }
          setState({ suggestions: [], loading: false, error: ERROR_MESSAGE })
        })
    }, debounceMs)

    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [searchTerm, debounceMs, limit])

  return state
}
