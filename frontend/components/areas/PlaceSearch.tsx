"use client";

import { Check, Loader2, LocateFixed, MapPin, Search, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { buttonStyles } from "@/components/ui/button";
import { api } from "@/lib/api";
import type { GeoPlace } from "@/lib/types";
import { cn } from "@/lib/utils";

const DEBOUNCE_MS = 250;

/** The browser's position, with an error message a person can act on. */
function devicePosition(): Promise<GeolocationPosition> {
  return new Promise((resolve, reject) => {
    if (!("geolocation" in navigator)) {
      reject(new Error("This browser cannot share a location. Type the area instead."));
      return;
    }
    if (!window.isSecureContext) {
      reject(new Error("Browsers only share a location with https pages or localhost. Open IdeaForm at localhost, or type the area."));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      resolve,
      (err) =>
        reject(
          new Error(
            err.code === err.PERMISSION_DENIED
              ? "Location access is blocked. Allow it from the icon beside the address bar, then press the button again."
              : err.code === err.TIMEOUT
                ? "Finding your position took too long. Try again, or type the area."
                : "Your device could not work out its position. Check that location is on, or type the area.",
          ),
        ),
      { enableHighAccuracy: true, timeout: 15_000, maximumAge: 60_000 },
    );
  });
}

/**
 * Search-as-you-type for areas, with the device's position as a button at the right end.
 * Typing asks the autocomplete service; Enter without a highlighted result searches the whole map.
 */
export function PlaceSearch({
  areas,
  full,
  onAdd,
  onSaveText,
}: {
  areas: GeoPlace[];
  /** no more areas can be added */
  full: boolean;
  onAdd: (place: GeoPlace) => Promise<void>;
  /** keep the typed words as the location when the map does not know them */
  onSaveText?: (text: string) => Promise<void>;
}) {
  const listId = useId();
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const pending = useRef<AbortController | null>(null);
  const skipNext = useRef(false);

  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState<GeoPlace[]>([]);
  const [searched, setSearched] = useState<{ query: string; final: boolean } | null>(null);
  const [searching, setSearching] = useState(false);
  const [active, setActive] = useState(-1);
  const [adding, setAdding] = useState(false);
  const [locating, setLocating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const query = text.trim().replace(/\s+/g, " ");
  const near = areas[0];
  const known = new Set(areas.map((area) => area.id));
  const wholeMap = query.length >= 2 && !(searched?.final && searched.query === query);
  const options = results.length + (wholeMap ? 1 : 0);

  async function search(final: boolean) {
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setSearching(true);
    setError(null);
    try {
      const found = await api.suggestPlaces(query, { final, near, signal: controller.signal });
      if (controller.signal.aborted) return;
      setResults(found.results);
      setSearched({ query, final });
      setActive(final && found.results.length > 0 ? 0 : -1);
    } catch (err) {
      if (controller.signal.aborted) return;
      setResults([]);
      setSearched({ query, final });
      setError(err instanceof Error ? err.message : "The map search did not answer.");
    } finally {
      if (pending.current === controller) setSearching(false);
    }
  }

  // search while typing: wait for a short pause, and drop answers to older text
  useEffect(() => {
    if (skipNext.current) {
      skipNext.current = false;
      return;
    }
    pending.current?.abort();
    setActive(-1);
    if (query.length < 2) {
      setResults([]);
      setSearched(null);
      setSearching(false);
      return;
    }
    setSearching(true);
    const timer = setTimeout(() => void search(false), DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only new text starts a search
  }, [query]);

  useEffect(() => () => pending.current?.abort(), []);

  useEffect(() => {
    function outside(event: PointerEvent) {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, []);

  function reset() {
    pending.current?.abort();
    setText("");
    setResults([]);
    setSearched(null);
    setSearching(false);
    setActive(-1);
    setOpen(false);
  }

  async function add(place: GeoPlace) {
    if (known.has(place.id)) {
      reset();
      return;
    }
    setAdding(true);
    setError(null);
    try {
      await onAdd(place);
      reset();
      input.current?.focus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add that area.");
    } finally {
      setAdding(false);
    }
  }

  async function locate() {
    setLocating(true);
    setError(null);
    setOpen(false);
    try {
      const { coords } = await devicePosition();
      await onAdd(await api.reversePlace(coords.latitude, coords.longitude));
      reset();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not use your position.");
    } finally {
      setLocating(false);
    }
  }

  async function saveText() {
    if (!onSaveText) return;
    setAdding(true);
    try {
      await onSaveText(query);
      reset();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the location.");
    } finally {
      setAdding(false);
    }
  }

  function choose(index: number) {
    if (index >= 0 && index < results.length) void add(results[index]);
    else if (wholeMap) void search(true);
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (options === 0) return;
      event.preventDefault();
      setOpen(true);
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((i) => (i < 0 ? (step > 0 ? 0 : options - 1) : (i + step + options) % options));
    } else if (event.key === "Enter") {
      event.preventDefault();
      setOpen(true);
      if (query.length >= 2) choose(active);
    } else if (event.key === "Escape") {
      if (open) setOpen(false);
      else reset();
    }
  }

  const showList = open && query.length >= 2 && !full;
  const nothing = searched?.query === query && !searching && results.length === 0;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex gap-2">
        <div ref={box} className="relative min-w-0 flex-1">
          <label htmlFor={`${listId}-input`} className="sr-only">
            Search for an area, sector or city
          </label>
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" />
          <input
            ref={input}
            id={`${listId}-input`}
            type="text"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={showList}
            aria-controls={`${listId}-list`}
            aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
            autoComplete="off"
            spellCheck={false}
            maxLength={200}
            value={text}
            disabled={full || adding}
            onChange={(event) => {
              setText(event.target.value);
              setError(null);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={onKeyDown}
            placeholder={
              full ? "Remove an area to add another" : areas.length ? "Add another area to compare" : "Area, sector or city, e.g. Gulberg, Lahore"
            }
            className="h-11 w-full rounded-lg border border-line bg-surface pr-10 pl-9 text-[14px] text-ink outline-none transition-colors placeholder:text-muted/70 focus:border-primary/60 focus:ring-4 focus:ring-primary/10 disabled:opacity-60"
          />
          <span className="absolute top-1/2 right-2 grid size-7 -translate-y-1/2 place-items-center text-muted">
            {searching || adding ? (
              <Loader2 className="size-4 animate-spin" aria-hidden />
            ) : text ? (
              <button
                type="button"
                onClick={() => {
                  reset();
                  input.current?.focus();
                }}
                aria-label="Clear the search"
                className="grid size-7 place-items-center rounded-md hover:bg-surface-soft hover:text-ink"
              >
                <X className="size-4" />
              </button>
            ) : null}
          </span>

          {showList && (
            <div className="absolute inset-x-0 top-full z-30 mt-1.5 overflow-hidden rounded-lg border border-line bg-surface shadow-e3">
              {searching && results.length === 0 && (
                <p className="px-3 py-2.5 text-[13px] text-muted">Searching the map…</p>
              )}
              {nothing && (
                <p className="px-3 py-2.5 text-[13px] leading-snug text-muted">
                  {error ??
                    (searched?.final
                      ? `The map has no place called “${query}”. Check the spelling, or add the city.`
                      : "No area starts with that yet.")}
                </p>
              )}
              <ul id={`${listId}-list`} role="listbox" aria-label="Matching places" className="max-h-80 overflow-y-auto">
                {results.map((place, index) => {
                  const rest = place.label.startsWith(place.name)
                    ? place.label.slice(place.name.length).replace(/^,\s*/, "")
                    : place.label;
                  return (
                    <li
                      key={place.id}
                      id={`${listId}-${index}`}
                      role="option"
                      aria-selected={active === index}
                      onPointerMove={() => setActive(index)}
                      onClick={() => void add(place)}
                      className={cn(
                        "flex cursor-pointer items-center gap-2.5 px-3 py-2.5 transition-colors",
                        active === index && "bg-surface-soft",
                      )}
                    >
                      <MapPin className="size-4 shrink-0 text-accent" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[13.5px] font-medium text-ink">{place.name}</span>
                        <span className="block truncate text-[12px] text-muted">{rest}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1 text-[11.5px] text-muted">
                        {known.has(place.id) ? (
                          <>
                            <Check className="size-3.5 text-success" /> Added
                          </>
                        ) : (
                          place.kind.replace(/_/g, " ")
                        )}
                      </span>
                    </li>
                  );
                })}
                {wholeMap && (
                  <li
                    id={`${listId}-${results.length}`}
                    role="option"
                    aria-selected={active === results.length}
                    onPointerMove={() => setActive(results.length)}
                    onClick={() => void search(true)}
                    className={cn(
                      "flex cursor-pointer items-center gap-2.5 px-3 py-2.5 text-[13px] text-primary transition-colors",
                      results.length > 0 && "border-t border-line",
                      active === results.length && "bg-surface-soft",
                    )}
                  >
                    <Search className="size-4 shrink-0" />
                    <span className="min-w-0 truncate">Search the whole map for “{query}”</span>
                  </li>
                )}
              </ul>
              {nothing && searched?.final && onSaveText && (
                <button
                  type="button"
                  onClick={() => void saveText()}
                  className="w-full border-t border-line px-3 py-2.5 text-left text-[13px] text-primary hover:bg-surface-soft"
                >
                  Keep “{query}” as the location without a map
                </button>
              )}
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={() => void locate()}
          disabled={locating || full || adding}
          aria-label="Use my current location"
          title="Use my current location"
          className={buttonStyles("secondary", "lg", "shrink-0 px-3 sm:px-4")}
        >
          {locating ? <Loader2 className="size-4 animate-spin" /> : <LocateFixed className="size-4 text-accent" />}
          <span className="hidden sm:inline">{locating ? "Finding you…" : "Use my location"}</span>
        </button>
      </div>
      {error && !(showList && nothing) && (
        <p role="alert" className="text-[12.5px] leading-snug text-danger">
          {error}
        </p>
      )}
      <p className="sr-only" aria-live="polite">
        {showList && !searching && searched?.query === query ? `${results.length} places found` : ""}
      </p>
    </div>
  );
}
