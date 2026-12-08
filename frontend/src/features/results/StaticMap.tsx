import { useState } from 'react'

const MAP_WIDTH = 640
const MAP_HEIGHT = 320
const MAP_ZOOM = 15

/**
 * Build a Google Static Maps image URL centered on a coordinate with a single
 * marker, or `null` when no public key is configured.
 *
 * This is a non-interactive image (no pan/zoom), used purely as a location
 * reference. The key is the public `PUBLIC_GOOGLE_MAPS_API_KEY`; the Static
 * Maps API must be enabled for that key's Google Cloud project.
 */
export function staticMapUrl(
  latitude: number,
  longitude: number,
): string | null {
  const key = import.meta.env.PUBLIC_GOOGLE_MAPS_API_KEY
  if (!key) return null

  const params = new URLSearchParams({
    center: `${latitude},${longitude}`,
    zoom: String(MAP_ZOOM),
    size: `${MAP_WIDTH}x${MAP_HEIGHT}`,
    scale: '2',
    maptype: 'roadmap',
    markers: `color:red|${latitude},${longitude}`,
    key,
  })
  return `https://maps.googleapis.com/maps/api/staticmap?${params.toString()}`
}

/**
 * A simple static Google map with a marker on the place, shown as a reference.
 * Renders nothing when no key is configured, and a small note if the image
 * cannot be loaded (e.g. the Static Maps API is not enabled).
 */
export default function StaticMap({
  latitude,
  longitude,
  label,
}: {
  latitude: number
  longitude: number
  label: string
}) {
  const [failed, setFailed] = useState(false)
  const url = staticMapUrl(latitude, longitude)

  if (!url) return null

  if (failed) {
    return (
      <p className="rounded-lg border border-dashed border-border px-3 py-2 text-xs text-muted-foreground">
        Map preview is unavailable.
      </p>
    )
  }

  return (
    <figure className="overflow-hidden rounded-lg border border-border">
      <img
        src={url}
        alt={`Map showing the location of ${label}`}
        width={MAP_WIDTH}
        height={MAP_HEIGHT}
        loading="lazy"
        className="h-44 w-full object-cover"
        onError={() => setFailed(true)}
      />
    </figure>
  )
}
