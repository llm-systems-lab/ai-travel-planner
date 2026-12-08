import { differenceInCalendarDays, format, parseISO } from 'date-fns'
import {
  Cloud,
  CloudDrizzle,
  CloudFog,
  CloudLightning,
  CloudRain,
  CloudSnow,
  CloudSun,
  Sun,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

/** Format a Decimal-as-string amount using the given currency code. */
export function formatMoney(
  value: string | null | undefined,
  currency: string | null | undefined,
): string | null {
  if (value === null || value === undefined || value === '') return null
  const amount = Number(value)
  if (!Number.isFinite(amount)) return currency ? `${value} ${currency}` : value
  if (currency) {
    try {
      return new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency,
        maximumFractionDigits: 2,
      }).format(amount)
    } catch {
      return `${amount} ${currency}`
    }
  }
  return String(amount)
}

function safeParse(value: string | null | undefined): Date | null {
  if (!value) return null
  const date = parseISO(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** e.g. "Mon, Dec 15". */
export function formatDate(value: string | null | undefined): string | null {
  const date = safeParse(value)
  return date ? format(date, 'EEE, MMM d') : null
}

/** e.g. "Dec 15, 08:00". */
export function formatDateTime(value: string | null | undefined): string | null {
  const date = safeParse(value)
  return date ? format(date, 'MMM d, HH:mm') : null
}

/** e.g. "08:00". Accepts an ISO datetime or an already-formatted "HH:mm" string. */
export function formatTime(value: string | null | undefined): string | null {
  if (!value) return null
  const date = safeParse(value)
  return date ? format(date, 'HH:mm') : value
}

/** e.g. 180 -> "3h", 45 -> "45m", 195 -> "3h 15m". */
export function formatDuration(
  minutes: number | null | undefined,
): string | null {
  if (minutes === null || minutes === undefined || minutes < 0) return null
  const hours = Math.floor(minutes / 60)
  const mins = minutes % 60
  if (hours === 0) return `${mins}m`
  if (mins === 0) return `${hours}h`
  return `${hours}h ${mins}m`
}

export function nightsBetween(
  start: string | null | undefined,
  end: string | null | undefined,
): number | null {
  const a = safeParse(start)
  const b = safeParse(end)
  if (!a || !b) return null
  const nights = differenceInCalendarDays(b, a)
  return nights > 0 ? nights : null
}

/** Add two Decimal-as-string amounts, returning a 2-decimal string (cents math). */
export function addAmounts(a: string, b: string): string | null {
  const na = Number(a)
  const nb = Number(b)
  if (!Number.isFinite(na) || !Number.isFinite(nb)) return null
  return ((Math.round(na * 100) + Math.round(nb * 100)) / 100).toFixed(2)
}

/** Return the index of the item whose key matches the target, or -1. */
export function indexOfByKey<T>(
  items: T[],
  key: (item: T) => string,
  target: T | null,
): number {
  if (!target) return -1
  const targetKey = key(target)
  return items.findIndex((item) => key(item) === targetKey)
}

/** Return the URL only when it is a valid http(s) link, otherwise null. */
export function safeUrl(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:' ? value : null
  } catch {
    return null
  }
}

const IMAGE_SIZE_QUERY_KEYS = new Set([
  'w',
  'h',
  'width',
  'height',
  'size',
  'quality',
  'q',
  'fit',
  'crop',
  'resize',
  'dpr',
])

/** Normalized identity of an image URL with size/quality markers removed. */
function imageIdentity(rawUrl: string): string {
  try {
    const url = new URL(rawUrl)
    url.hash = ''
    for (const key of [...url.searchParams.keys()]) {
      if (IMAGE_SIZE_QUERY_KEYS.has(key.toLowerCase())) {
        url.searchParams.delete(key)
      }
    }
    // Google/user-content size suffix carried in the path: "...=w1024-h768".
    url.pathname = url.pathname.replace(/=[^/]*$/, '')
    // Trailing "-1024x768" / "_1024x768" / "/1024x768" size tokens.
    url.pathname = url.pathname.replace(/[-_/]\d{2,4}x\d{2,4}(?=\.\w+$|$)/, '')
    return url.toString()
  } catch {
    return rawUrl
  }
}

/** Largest pixel dimension implied by a URL's size markers (0 when unknown). */
function imageSize(rawUrl: string): number {
  const scores: number[] = []
  try {
    const url = new URL(rawUrl)
    for (const [key, value] of url.searchParams) {
      if (IMAGE_SIZE_QUERY_KEYS.has(key.toLowerCase())) {
        const parsed = Number(value)
        if (Number.isFinite(parsed)) scores.push(parsed)
      }
    }
  } catch {
    // Fall through to the path/prefix markers below.
  }
  for (const match of rawUrl.matchAll(/[=-](?:w|h|s)(\d{2,4})/gi)) {
    scores.push(Number(match[1]))
  }
  for (const match of rawUrl.matchAll(/[-_/](\d{2,4})x(\d{2,4})/g)) {
    scores.push(Number(match[1]), Number(match[2]))
  }
  return scores.length > 0 ? Math.max(...scores) : 0
}

/**
 * Collapse the same photo offered at multiple sizes to its highest-quality URL
 * (e.g. drop a `=w200-h150` thumbnail when the `=w1600-h1600` original exists).
 * Order is preserved; when no size is encoded, the first occurrence wins.
 */
export function dedupeImages(images: string[]): string[] {
  const best = new Map<string, { url: string; size: number; index: number }>()
  images.forEach((url, index) => {
    const key = imageIdentity(url)
    const size = imageSize(url)
    const current = best.get(key)
    if (!current) {
      best.set(key, { url, size, index })
    } else if (size > current.size) {
      best.set(key, { url, size, index: current.index })
    }
  })
  return [...best.values()]
    .sort((a, b) => a.index - b.index)
    .map((entry) => entry.url)
}

/** Map a WMO weather code to a short label and Lucide icon. */
export function weatherInfo(code: number | null | undefined): {
  label: string
  icon: LucideIcon
} {
  if (code === null || code === undefined) return { label: '—', icon: Cloud }
  if (code === 0) return { label: 'Clear', icon: Sun }
  if (code === 1 || code === 2) return { label: 'Partly cloudy', icon: CloudSun }
  if (code === 3) return { label: 'Overcast', icon: Cloud }
  if (code === 45 || code === 48) return { label: 'Fog', icon: CloudFog }
  if (code >= 51 && code <= 57) return { label: 'Drizzle', icon: CloudDrizzle }
  if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) {
    return { label: 'Rain', icon: CloudRain }
  }
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) {
    return { label: 'Snow', icon: CloudSnow }
  }
  if (code >= 95) return { label: 'Thunderstorm', icon: CloudLightning }
  return { label: 'Cloudy', icon: Cloud }
}
