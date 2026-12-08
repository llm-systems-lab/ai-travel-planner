import { ChevronLeft, ChevronRight, ImageOff, Images } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@/components/ui/dialog'

import { dedupeImages, safeUrl } from './format'

/**
 * Hotel photo: a cover image that opens a larger gallery in a Dialog.
 *
 * Only verified absolute http(s) URLs are used. Images that fail to load are
 * dropped, and when none are usable a clean placeholder is shown so a card is
 * never left with a broken image. The gallery is a carousel: it has previous/
 * next buttons overlaying the photo and supports the left/right arrow keys.
 */
export default function HotelImages({
  name,
  images,
}: {
  name: string
  images: string[]
}) {
  const candidates = useMemo(
    () =>
      dedupeImages(
        images.map(safeUrl).filter((url): url is string => url !== null),
      ),
    [images],
  )
  const [broken, setBroken] = useState<string[]>([])
  const [galleryOpen, setGalleryOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)

  const markBroken = (url: string) =>
    setBroken((current) =>
      current.includes(url) ? current : [...current, url],
    )

  const usable = candidates.filter((url) => !broken.includes(url))
  const cover = usable[0] ?? null
  const showNav = usable.length > 1
  const active = usable[activeIndex] ?? null

  // Start the gallery on the first photo each time it is opened.
  useEffect(() => {
    if (galleryOpen) setActiveIndex(0)
  }, [galleryOpen])

  // Keep the index valid when a photo is dropped for failing to load.
  useEffect(() => {
    setActiveIndex((current) =>
      usable.length === 0 ? 0 : Math.min(current, usable.length - 1),
    )
  }, [usable.length])

  // Arrow keys navigate the gallery while it is open.
  useEffect(() => {
    if (!galleryOpen || !showNav) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'ArrowLeft') {
        event.preventDefault()
        setActiveIndex((current) => (current - 1 + usable.length) % usable.length)
      } else if (event.key === 'ArrowRight') {
        event.preventDefault()
        setActiveIndex((current) => (current + 1) % usable.length)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [galleryOpen, showNav, usable.length])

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

          <div className="relative">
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

            {active && showNav ? (
              <>
                <button
                  type="button"
                  aria-label="Previous photo"
                  onClick={() =>
                    setActiveIndex(
                      (current) => (current - 1 + usable.length) % usable.length,
                    )
                  }
                  className="absolute top-1/2 left-2 inline-flex size-9 -translate-y-1/2 items-center justify-center rounded-full bg-slate-900/60 text-white transition hover:bg-slate-900/80"
                >
                  <ChevronLeft className="size-5" />
                </button>
                <button
                  type="button"
                  aria-label="Next photo"
                  onClick={() =>
                    setActiveIndex((current) => (current + 1) % usable.length)
                  }
                  className="absolute top-1/2 right-2 inline-flex size-9 -translate-y-1/2 items-center justify-center rounded-full bg-slate-900/60 text-white transition hover:bg-slate-900/80"
                >
                  <ChevronRight className="size-5" />
                </button>
                <span className="absolute right-2 bottom-2 rounded-full bg-slate-900/70 px-2 py-0.5 text-[11px] font-medium text-white">
                  {activeIndex + 1} / {usable.length}
                </span>
              </>
            ) : null}
          </div>

          {showNav ? (
            <div className="flex gap-2 overflow-x-auto pb-1">
              {usable.map((url, index) => (
                <button
                  key={url}
                  type="button"
                  onClick={() => setActiveIndex(index)}
                  aria-label={`Show photo ${index + 1}`}
                  aria-current={index === activeIndex}
                  className={`h-16 w-24 shrink-0 overflow-hidden rounded-md ring-2 transition ${
                    index === activeIndex ? 'ring-blue-600' : 'ring-transparent'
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
