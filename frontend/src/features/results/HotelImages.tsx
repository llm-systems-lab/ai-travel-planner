import { ImageOff, Images } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@/components/ui/dialog'

import { safeUrl } from './format'

/**
 * Hotel photo: a cover image that opens a larger gallery in a Dialog.
 *
 * Only verified absolute http(s) URLs are used. Images that fail to load are
 * dropped, and when none are usable a clean placeholder is shown so a card is
 * never left with a broken image.
 */
export default function HotelImages({
  name,
  images,
}: {
  name: string
  images: string[]
}) {
  const candidates = useMemo(
    () => images.map(safeUrl).filter((url): url is string => url !== null),
    [images],
  )
  const [broken, setBroken] = useState<string[]>([])
  const [galleryOpen, setGalleryOpen] = useState(false)
  const [active, setActive] = useState<string | null>(null)

  const markBroken = (url: string) =>
    setBroken((current) =>
      current.includes(url) ? current : [...current, url],
    )

  const usable = candidates.filter((url) => !broken.includes(url))
  const cover = usable[0] ?? null

  // Start the gallery on the first photo each time it is opened.
  useEffect(() => {
    if (galleryOpen) setActive(usable[0] ?? null)
  }, [galleryOpen])

  if (!cover) {
    return (
      <div className="flex aspect-[16/9] w-full flex-col items-center justify-center gap-1 rounded-xl bg-muted text-muted-foreground">
        <ImageOff className="size-5" />
        <span className="text-[11px]">No photos available</span>
      </div>
    )
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setGalleryOpen(true)}
        aria-label={`View ${usable.length} photo${usable.length === 1 ? '' : 's'} of ${name}`}
        className="group relative block aspect-[16/9] w-full overflow-hidden rounded-xl ring-1 ring-slate-200/70"
      >
        <img
          src={cover}
          alt={name}
          loading="lazy"
          onError={() => markBroken(cover)}
          className="h-full w-full object-cover transition duration-300 group-hover:scale-[1.03]"
        />
        {usable.length > 1 ? (
          <span className="absolute right-2 bottom-2 inline-flex items-center gap-1 rounded-full bg-slate-900/70 px-2 py-0.5 text-[11px] font-medium text-white">
            <Images className="size-3" />
            {usable.length}
          </span>
        ) : null}
      </button>

      <Dialog open={galleryOpen} onOpenChange={setGalleryOpen}>
        <DialogContent className="sm:max-w-2xl">
          <DialogTitle>{name}</DialogTitle>
          <DialogDescription className="sr-only">
            Photos of {name}
          </DialogDescription>

          {active ? (
            <img
              src={active}
              alt={name}
              onError={() => markBroken(active)}
              className="max-h-[55vh] w-full rounded-lg bg-slate-100 object-contain ring-1 ring-slate-200/70"
            />
          ) : (
            <p className="text-sm text-muted-foreground">
              No photos available.
            </p>
          )}

          {usable.length > 1 ? (
            <div className="flex gap-2 overflow-x-auto pb-1">
              {usable.map((url) => (
                <button
                  key={url}
                  type="button"
                  onClick={() => setActive(url)}
                  aria-label="Show photo"
                  aria-current={url === active}
                  className={`h-16 w-24 shrink-0 overflow-hidden rounded-md ring-2 transition ${
                    url === active ? 'ring-blue-600' : 'ring-transparent'
                  }`}
                >
                  <img
                    src={url}
                    alt=""
                    loading="lazy"
                    onError={() => markBroken(url)}
                    className="h-full w-full object-cover"
                  />
                </button>
              ))}
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </>
  )
}
