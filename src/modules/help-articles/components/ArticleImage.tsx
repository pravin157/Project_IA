'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ImageOff, X, ZoomIn } from 'lucide-react';

interface ArticleImageProps {
  src: string;
  alt: string;
}

/** Lazy-loaded screenshot with keyboard-accessible click-to-enlarge. */
export function ArticleImage({ src, alt }: ArticleImageProps) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  const close = useCallback(() => {
    setOpen(false);
    triggerRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, close]);

  if (failed) {
    return (
      <span className="my-4 flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800" role="note">
        <ImageOff className="h-4 w-4 shrink-0" aria-hidden />
        <span>
          Image could not be loaded.{' '}
          <a href={src} target="_blank" rel="noopener noreferrer" className="font-semibold underline">
            Open image
          </a>
        </span>
      </span>
    );
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen(true)}
        className="group relative my-4 block max-w-full cursor-zoom-in rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40 focus-visible:ring-offset-2"
        aria-label={`Enlarge image: ${alt}`}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- remote Freshdesk screenshots of unknown size */}
        <img
          src={src}
          alt={alt}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
          className="h-auto max-h-[560px] w-auto max-w-full rounded-lg border border-slate-200 bg-slate-50 shadow-sm"
        />
        <span className="pointer-events-none absolute right-2 top-2 rounded-md bg-white/90 p-1 text-slate-600 opacity-0 shadow-sm transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden>
          <ZoomIn className="h-4 w-4" />
        </span>
      </button>
      {open &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={alt}
            className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/80 p-4 backdrop-blur-sm"
            onClick={close}
          >
            <button
              ref={closeRef}
              type="button"
              onClick={close}
              className="absolute right-4 top-4 rounded-lg bg-white p-2 text-slate-700 shadow-md hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white"
              aria-label="Close image"
            >
              <X className="h-5 w-5" />
            </button>
            {/* eslint-disable-next-line @next/next/no-img-element -- enlarged view of the same screenshot */}
            <img
              src={src}
              alt={alt}
              referrerPolicy="no-referrer"
              className="max-h-full max-w-full rounded-lg bg-white object-contain shadow-2xl"
              onClick={(event) => event.stopPropagation()}
            />
          </div>,
          document.body
        )}
    </>
  );
}
