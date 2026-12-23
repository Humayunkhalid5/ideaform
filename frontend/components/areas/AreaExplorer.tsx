"use client";

import { KeyRound, Layers, Loader2, MapPin, MapPinOff, RefreshCw, SearchX, Star, X } from "lucide-react";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ListingCard } from "@/components/areas/ListingCard";
import { PlaceSearch } from "@/components/areas/PlaceSearch";
import { RentalList } from "@/components/areas/RentalList";
import { ErrorNotice } from "@/components/states/ErrorNotice";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { CATEGORY_ORDER, domId, formatDistance, listingKey, PLACE_CATEGORIES, rentalPin, shortLabel, type PlacedListing } from "@/lib/places";
import type { AreasResponse, GeoPlace, PlaceCategory, PlaceNeeds, PlacesResponse, RentalsResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

const MAP_HEIGHT = "h-[320px] sm:h-[440px]";

// Leaflet needs a window: the map is only ever loaded in the browser
const EcosystemMap = dynamic(() => import("@/components/areas/EcosystemMap"), {
  ssr: false,
  loading: () => <Skeleton className={cn("w-full", MAP_HEIGHT)} />,
});

const MAX_AREAS = 6;
const FIRST_SHOWN = 6;
const ALL = "all";
/** how often to ask again while official pages are still being read */
const MAX_ROUNDS = 4;

interface AreaState {
  /** loading: map data; reading: map data shown, official websites still being read */
  status: "loading" | "reading" | "ready" | "error";
  data?: PlacesResponse;
  error?: string;
}

interface RentState {
  loading: boolean;
  data?: RentalsResponse;
  error?: string;
}

function scrollTo(id: string, block: ScrollLogicalPosition) {
  // after React has drawn it (a hidden card may have just been revealed)
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      const target = document.getElementById(id);
      const from = window.scrollY;
      target?.scrollIntoView({ behavior: "smooth", block });
      // some embedded browsers ignore smooth scrolling: go there directly
      setTimeout(() => {
        if (Math.abs(window.scrollY - from) < 2) target?.scrollIntoView({ behavior: "instant", block });
      }, 300);
    }),
  );
}

/** Counts per category, area by area. */
function Comparison({ areas, states }: { areas: GeoPlace[]; states: Record<string, AreaState> }) {
  const rows = CATEGORY_ORDER.filter((c) => areas.some((a) => states[a.id]?.data?.listings.some((l) => l.category === c)));
  if (rows.length === 0) return null;
  const cell = (area: GeoPlace, test: (l: PlacesResponse["listings"][number]) => boolean, category?: PlaceCategory) => {
    const data = states[area.id]?.data;
    if (!data) return states[area.id]?.status === "error" ? "n/a" : "…";
    const hits = data.listings.filter(test);
    if (hits.length === 0) return <span className="text-muted">0</span>;
    return (
      <>
        <span className="font-medium text-ink">{hits.length}{category && data.more_in.includes(category) ? "+" : ""}</span>{" "}
        <span className="text-[11.5px] text-muted">nearest {formatDistance(Math.min(...hits.map((l) => l.distance_m)))}</span>
      </>
    );
  };
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[480px] border-collapse text-[13px]">
        <caption className="sr-only">Places found around each area</caption>
        <thead>
          <tr className="border-b border-line text-left">
            <th scope="col" className="py-2 pr-4 font-medium text-muted">Found nearby</th>
            {areas.map((area) => (
              <th key={area.id} scope="col" className="px-3 py-2 font-medium text-ink">{shortLabel(area)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((category) => {
            const { icon: Icon, label, color } = PLACE_CATEGORIES[category];
            return (
              <tr key={category} className="border-b border-line">
                <th scope="row" className="py-2 pr-4 text-left font-normal text-ink">
                  <span className="inline-flex items-center gap-2"><Icon className="size-3.5 shrink-0" style={{ color }} /> {label}</span>
                </th>
                {areas.map((area) => <td key={area.id} className="px-3 py-2 tabular">{cell(area, (l) => l.category === category, category)}</td>)}
              </tr>
            );
          })}
          <tr>
            <th scope="row" className="py-2 pr-4 text-left font-normal text-ink">
              <span className="inline-flex items-center gap-2"><KeyRound className="size-3.5 shrink-0 text-success" /> Source says space to rent</span>
            </th>
            {areas.map((area) => <td key={area.id} className="px-3 py-2 tabular">{cell(area, (l) => l.offers_rent)}</td>)}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

/**
 * The project's areas: search and add them, compare them on one map, and read what is around
 * each one. Only the kinds of places this idea needs are looked for (`PlaceNeeds`), and every
 * listing carries the source it was read from.
 */
export function AreaExplorer({
  projectId,
  purpose,
  onLocationChange,
}: {
  projectId: string;
  /** one line on what the location is used for */
  purpose: string;
  /** the project's location (its first area) changed */
  onLocationChange: (location: string | null) => void;
}) {
  const [areas, setAreas] = useState<GeoPlace[] | null>(null);
  const [location, setLocation] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [states, setStates] = useState<Record<string, AreaState>>({});
  const [needs, setNeeds] = useState<PlaceNeeds | null>(null);
  const [needsError, setNeedsError] = useState<string | null>(null);
  const [rents, setRents] = useState<Record<string, RentState>>({});
  const [tab, setTab] = useState<string>(ALL);
  const [categories, setCategories] = useState<PlaceCategory[]>([]);
  const [rentOnly, setRentOnly] = useState(false);
  const [selected, setSelected] = useState<{ key: string; id: string } | null>(null);
  const [expanded, setExpanded] = useState<string[]>([]);
  const [changing, setChanging] = useState<string | null>(null);
  const running = useRef(new Map<string, AbortController>());

  /** Map data first, then the same list with what the official websites say. */
  const explore = useCallback(
    async (areaId: string, refresh = false) => {
      running.current.get(areaId)?.abort();
      const controller = new AbortController();
      const { signal } = controller;
      running.current.set(areaId, controller);
      const put = (next: (old: AreaState | undefined) => AreaState) => {
        if (!signal.aborted) setStates((all) => ({ ...all, [areaId]: next(all[areaId]) }));
      };
      put((old) => ({ status: "loading", data: refresh ? old?.data : undefined }));
      let data: PlacesResponse;
      try {
        data = await api.areaPlaces(projectId, areaId, { refresh, signal });
      } catch (err) {
        put((old) => ({ status: "error", data: old?.data, error: err instanceof Error ? err.message : "Could not read the map data." }));
        return;
      }
      put(() => ({ status: "reading", data }));
      try {
        for (let round = 1; round <= MAX_ROUNDS; round += 1) {
          data = await api.areaPlaces(projectId, areaId, { web: true, refresh: refresh && round === 1, signal });
          const more = data.pending && round < MAX_ROUNDS;
          put(() => ({ status: more ? "reading" : "ready", data }));
          if (!more) break;
        }
      } catch {
        const notices = [...data.notices, "The official websites could not be read this time. The map entries below are complete."];
        put(() => ({ status: "ready", data: { ...data, partial: true, notices } }));
      }
    },
    [projectId],
  );

  const readRents = useCallback(
    async (areaId: string, refresh = false) => {
      setRents((all) => ({ ...all, [areaId]: { loading: true, data: all[areaId]?.data } }));
      try {
        const data = await api.areaRentals(projectId, areaId, { refresh });
        setRents((all) => ({ ...all, [areaId]: { loading: false, data } }));
      } catch (err) {
        const message = err instanceof Error ? err.message : "Could not read the rent adverts.";
        setRents((all) => ({ ...all, [areaId]: { loading: false, data: all[areaId]?.data, error: message } }));
      }
    },
    [projectId],
  );

  const loadNeeds = useCallback(async () => {
    setNeedsError(null);
    try {
      setNeeds(await api.placeNeeds(projectId));
    } catch (err) {
      setNeedsError(err instanceof Error ? err.message : "Could not work out which places this idea needs.");
    }
  }, [projectId]);

  const receive = useCallback((next: AreasResponse) => {
    setAreas(next.areas);
    setLocation(next.location);
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      receive(await api.areas(projectId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the areas.");
    }
  }, [projectId, receive]);

  useEffect(() => {
    void load();
    void loadNeeds();
  }, [load, loadNeeds]);

  useEffect(() => {
    const all = running.current;
    return () => {
      all.forEach((controller) => controller.abort());
      all.clear();
    };
  }, []);

  // every area is explored once; a removed one stops
  useEffect(() => {
    if (!areas || !needs) return; // which places to look for depends on the idea
    const wanted = needs.needs_space || needs.place_kinds.length > 0;
    const ids = new Set(areas.map((area) => area.id));
    for (const area of areas) {
      if (!wanted || running.current.has(area.id)) continue;
      void explore(area.id);
      if (needs.needs_space) void readRents(area.id);
    }
    for (const [areaId, controller] of running.current) {
      if (ids.has(areaId)) continue;
      controller.abort();
      running.current.delete(areaId);
      setStates(({ [areaId]: _gone, ...rest }) => rest);
    }
    setTab((current) => (current === ALL || ids.has(current) ? current : ALL));
    setSelected((current) => (current && !ids.has(current.key.split("|")[0]) ? null : current));
  }, [areas, needs, explore, readRents]);

  async function change(areaId: string, action: () => Promise<AreasResponse>) {
    setChanging(areaId);
    setError(null);
    try {
      const next = await action();
      const moved = next.location !== location;
      receive(next);
      if (moved) onLocationChange(next.location);
      return next;
    } finally {
      setChanging(null);
    }
  }

  async function add(place: GeoPlace) {
    const next = await change(place.id, () => api.addArea(projectId, place));
    const added = next.areas.find((area) => area.id === place.id);
    setSelected(null);
    // a first area fills the page; another one is put beside it for comparison
    setTab(next.areas.length > 1 || !added ? ALL : added.id);
  }

  async function saveText(text: string) {
    const updated = await api.updateProject(projectId, { location: text });
    setLocation(updated.location);
    onLocationChange(updated.location);
    await load();
  }

  const guard = (work: Promise<unknown>) =>
    void work.catch((err) => setError(err instanceof Error ? err.message : "Could not save that change."));

  const shownAreas = useMemo(() => (areas ?? []).filter((area) => tab === ALL || area.id === tab), [areas, tab]);

  const inTab = useMemo(
    () =>
      shownAreas.flatMap((area) => {
        const rent = rents[area.id]?.data;
        const adverts = rent?.listings ?? [];
        return [
          ...adverts.map((r) => rentalPin(r, area.id, rent!.checked_at)),
          ...(states[area.id]?.data?.listings ?? [])
            // with real adverts to call, estate agents add nothing
            .filter((l) => adverts.length === 0 || l.kind !== "Real estate agent")
            .map((l): PlacedListing => ({ ...l, areaId: area.id, key: listingKey(area.id, l.id) })),
        ];
      }),
    [shownAreas, states, rents],
  );
  const visible = useMemo(
    () =>
      inTab
        .filter((l) => (categories.length === 0 || categories.includes(l.category)) && (!rentOnly || l.offers_rent))
        // incubators and workspaces first, each kind from the nearest out
        .sort((a, b) => CATEGORY_ORDER.indexOf(a.category) - CATEGORY_ORDER.indexOf(b.category) || a.distance_m - b.distance_m),
    [inTab, categories, rentOnly],
  );
  // a place near two areas is one pin, measured from the nearer area
  const onMap = useMemo(() => {
    const nearest = new Map<string, PlacedListing>();
    for (const item of visible) {
      const known = nearest.get(item.id);
      if (!known || item.distance_m < known.distance_m) nearest.set(item.id, item);
    }
    return [...nearest.values()];
  }, [visible]);
  const mapAreas = useMemo(
    () =>
      shownAreas.map((area) => ({
        ...area,
        number: (areas ?? []).indexOf(area) + 1,
        radius_m: states[area.id]?.data?.radius_m ?? null,
      })),
    [shownAreas, areas, states],
  );
  const counts = useMemo(() => {
    const out = new Map<PlaceCategory, Set<string>>();
    for (const l of inTab) out.set(l.category, (out.get(l.category) ?? new Set()).add(l.id));
    return out;
  }, [inTab]);
  const placesIn = (areaId: string) => inTab.filter((l) => l.areaId === areaId && l.category !== "space");
  // the card of support places: only when this idea has a use for them, or no rents could be read
  const hasPlaces =
    (needs?.place_kinds.length ?? 0) > 0 ||
    shownAreas.some((area) => rents[area.id]?.loading === false && (placesIn(area.id).length > 0 || states[area.id]?.status === "error"));
  const total = new Set(inTab.map((l) => l.id)).size;
  const rentable = new Set(inTab.filter((l) => l.offers_rent && l.category !== "space").map((l) => l.id)).size;
  const filtered = categories.length > 0 || rentOnly;
  const fitKey = [tab, shownAreas.map((a) => a.id).join(), onMap.length, categories.join(), rentOnly].join("/");

  const select = useCallback((listing: PlacedListing | null) => {
    setSelected((current) => {
      if (!listing) return null;
      return current?.id === listing.id ? current : { key: listing.key, id: listing.id };
    });
    if (listing) setExpanded((open) => (open.includes(listing.areaId) ? open : openIfHidden(open, listing)));
  }, []);

  // a card beyond the first few is revealed when its pin is chosen
  function openIfHidden(open: string[], listing: PlacedListing): string[] {
    const group = visibleRef.current.filter((l) => l.areaId === listing.areaId && l.category !== "space");
    return group.findIndex((l) => l.key === listing.key) >= FIRST_SHOWN ? [...open, listing.areaId] : open;
  }
  const visibleRef = useRef(visible);
  visibleRef.current = visible;

  function toggle(category: PlaceCategory) {
    setCategories((all) => (all.includes(category) ? all.filter((c) => c !== category) : [...all, category]));
    setSelected(null);
  }

  function clearFilters() {
    setCategories([]);
    setRentOnly(false);
  }

  const chip = "inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border px-3 text-[12.5px] font-medium transition-colors";
  const off = "border-line bg-surface text-muted hover:bg-surface-soft hover:text-ink";
  const on = "border-primary/40 bg-primary-soft text-primary";

  return (
    <>
      <section aria-label="Location" className="if-card flex flex-col gap-4 p-5">
        <div className="flex flex-col gap-1">
          <h3 className="flex items-center gap-1.5 t-sub text-ink">
            <MapPin className="size-4 text-accent" /> Location
          </h3>
          <p className="max-w-3xl text-[13px] leading-snug text-muted">
            Add one area, or up to {MAX_AREAS} to compare. {purpose}
          </p>
        </div>

        <PlaceSearch
          areas={areas ?? []}
          full={(areas?.length ?? 0) >= MAX_AREAS}
          onAdd={add}
          onSaveText={areas && areas.length === 0 ? saveText : undefined}
        />

        {needs && (
          <div className="flex flex-col gap-1 rounded-lg bg-surface-soft px-3.5 py-3 text-[13px] leading-snug">
            <p className="font-medium text-ink">{needs.summary}</p>
            {needs.not_needed && <p className="text-muted">{needs.not_needed}</p>}
            {needs.needs_space && needs.must_have.length > 0 && (
              <p className="text-muted">Check on a visit: {needs.must_have.join(", ")}.</p>
            )}
          </div>
        )}
        {needsError && <ErrorNotice message={needsError} onRetry={loadNeeds} />}
        {error && <ErrorNotice message={error} onRetry={load} />}

        {areas === null && !error ? (
          <>
            <Skeleton className="h-9 w-64 max-w-full rounded-full" />
            <Skeleton className={cn("w-full", MAP_HEIGHT)} />
          </>
        ) : areas && areas.length > 0 ? (
          <>
            <div role="group" aria-label="Selected areas" className="flex flex-wrap gap-2">
              {areas.length > 1 && (
                <button type="button" aria-pressed={tab === ALL} onClick={() => { setTab(ALL); setSelected(null); }} className={cn(chip, tab === ALL ? on : off)}>
                  <Layers className="size-3.5" /> All areas
                </button>
              )}
              {areas.map((area, index) => {
                const active = tab === area.id || (areas.length === 1 && tab === ALL);
                const status = states[area.id]?.status;
                return (
                  <span key={area.id} className={cn(chip, "max-w-full min-w-0 gap-0 px-0", active ? on : off)}>
                    <button
                      type="button"
                      aria-pressed={active}
                      title={area.label}
                      onClick={() => { setTab(area.id); setSelected(null); }}
                      className="flex h-full min-w-0 items-center gap-1.5 rounded-l-full pl-3"
                    >
                      {status === "loading" || status === "reading" ? (
                        <Loader2 className="size-3.5 shrink-0 animate-spin" aria-label="Loading places" />
                      ) : (
                        <span className="font-mono text-[11.5px]">{index + 1}</span>
                      )}
                      <span className="truncate">{shortLabel(area)}</span>
                    </button>
                    {index === 0 ? (
                      <span className="ml-1.5 inline-flex shrink-0" title="The project's location: the analysis uses this area">
                        <Star className="size-3.5 fill-current" aria-label="The project's location" />
                      </span>
                    ) : (
                      <button
                        type="button"
                        disabled={changing !== null}
                        onClick={() => guard(change(area.id, () => api.mainArea(projectId, area.id)))}
                        aria-label={`Use ${shortLabel(area)} as the project's location`}
                        title="Use as the project's location"
                        className="ml-0.5 grid size-7 shrink-0 place-items-center rounded-full hover:text-primary"
                      >
                        <Star className="size-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={changing !== null}
                      onClick={() => guard(change(area.id, () => api.removeArea(projectId, area.id)))}
                      aria-label={`Remove ${shortLabel(area)}`}
                      title="Remove"
                      className="mr-1 grid size-7 shrink-0 place-items-center rounded-full hover:text-danger"
                    >
                      {changing === area.id ? <Loader2 className="size-3.5 animate-spin" /> : <X className="size-3.5" />}
                    </button>
                  </span>
                );
              })}
            </div>

            <div id="area-map" className="flex scroll-mt-24 flex-col gap-3">
              <EcosystemMap
                areas={mapAreas}
                listings={onMap}
                selectedId={selected?.id ?? null}
                fitKey={fitKey}
                onSelect={select}
                onDetails={(listing) => {
                  select(listing);
                  scrollTo(domId(listing.key), "center");
                }}
              />
              {total > 0 && (
                <div role="group" aria-label="Filter by category" className="flex flex-wrap gap-2">
                  <button type="button" aria-pressed={!filtered} onClick={clearFilters} className={cn(chip, filtered ? off : on)}>
                    All <span className="font-mono text-[11.5px]">{total}</span>
                  </button>
                  {CATEGORY_ORDER.filter((c) => counts.has(c)).map((category) => {
                    const { icon: Icon, label, color } = PLACE_CATEGORIES[category];
                    const active = categories.includes(category);
                    return (
                      <button key={category} type="button" aria-pressed={active} onClick={() => toggle(category)} className={cn(chip, active ? on : off)}>
                        <Icon className="size-3.5" style={{ color }} /> {label}
                        <span className="font-mono text-[11.5px]">{counts.get(category)?.size}</span>
                      </button>
                    );
                  })}
                  {rentable > 0 && (
                    <button
                      type="button"
                      aria-pressed={rentOnly}
                      title="The source itself says space can be rented"
                      onClick={() => { setRentOnly(!rentOnly); setSelected(null); }}
                      className={cn(chip, rentOnly ? on : off)}
                    >
                      <KeyRound className="size-3.5 text-success" /> Space to rent
                      <span className="font-mono text-[11.5px]">{rentable}</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          </>
        ) : areas ? (
          <div className={cn("flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-line px-6 text-center", MAP_HEIGHT)}>
            <span className="grid size-12 place-items-center rounded-full bg-surface-soft text-muted">
              <MapPinOff className="size-5" />
            </span>
            <div className="flex max-w-md flex-col gap-1">
              <h4 className="t-sub text-ink">{location ? `“${location}” is not on the map yet` : "No area chosen"}</h4>
              <p className="text-[13px] leading-snug text-muted">
                {location
                  ? "It is saved as the location. Search for it above to see what is around it."
                  : "Search for an area above, or use your location, to see the places this idea needs around it."}
              </p>
            </div>
          </div>
        ) : null}
      </section>

      {areas && areas.length > 0 && needs?.needs_space && (
        <Card data-shown="" className="flex flex-col gap-6">
          <div className="flex flex-col gap-1">
            <h3 className="t-title text-ink">Places to rent</h3>
            <p className="max-w-3xl text-[13px] leading-snug text-muted">
              Asking rents copied from today&apos;s adverts, cheaper and more expensive. Your plan is calculated with the best value only. Confirm the rent, and that your use is allowed there, before you decide.
            </p>
          </div>
          {shownAreas.map((area) => (
            <RentalList
              key={area.id}
              area={area}
              needs={needs}
              data={rents[area.id]?.data}
              loading={rents[area.id]?.loading ?? true}
              error={rents[area.id]?.error}
              selectedKey={selected?.key ?? null}
              onShow={(r) => {
                setSelected({ key: listingKey(area.id, r.id), id: r.id });
                clearFilters();
                scrollTo("area-map", "start");
              }}
              onRefresh={() => void readRents(area.id, true)}
            />
          ))}
        </Card>
      )}

      {areas && areas.length > 0 && hasPlaces && (
        // shown at once: the reveal waits for a share of the card, and this one can be many screens tall
        <Card data-shown="" className="flex flex-col gap-6">
          <div className="flex flex-col gap-1">
            <h3 className="t-title text-ink">{(needs?.place_kinds.length ?? 0) > 0 ? "Support and workspaces" : "Who can help you rent"} around {tab === ALL && areas.length > 1 ? "your areas" : shortLabel(shownAreas[0] ?? areas[0])}</h3>
            <p className="max-w-3xl text-[13px] leading-snug text-muted">
              Each place links to the page it was read from, with the words found there. Anything without an address or a source is left out.
            </p>
          </div>

          {tab === ALL && areas.length > 1 && <Comparison areas={areas} states={states} />}

          {shownAreas.map((area) => {
            const state = states[area.id];
            const data = state?.data;
            const all = placesIn(area.id);
            const group = visible.filter((l) => l.areaId === area.id && l.category !== "space");
            const open = expanded.includes(area.id);
            const shown = open ? group : group.slice(0, FIRST_SHOWN);
            return (
              <section key={area.id} aria-label={area.label} className="flex flex-col gap-3 border-t border-line pt-5">
                <div className="flex flex-col items-start gap-2 sm:flex-row sm:justify-between">
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <h4 className="t-sub break-words text-ink">{area.label}</h4>
                    <p className="text-[12.5px] leading-snug text-muted" aria-live="polite">
                      {!state || (state.status === "loading" && !data)
                        ? "Searching OpenStreetMap and Wikidata around this area…"
                        : data
                          ? [
                              filtered ? `${group.length} of ${all.length} places` : `${all.length} places`,
                              `within ${formatDistance(data.wide_radius_m)}`,
                              data.websites_checked ? `${data.websites_read} official websites read` : "",
                              data.excluded ? `${data.excluded} left out without an address` : "",
                              data.capped ? `${data.capped} farther ones not listed` : "",
                            ].filter(Boolean).join(" · ")
                          : ""}
                    </p>
                    {state?.status === "reading" && (
                      <p className="flex items-center gap-1.5 text-[12.5px] text-primary" role="status">
                        <Loader2 className="size-3.5 animate-spin" /> Reading the official websites for more detail…
                      </p>
                    )}
                  </div>
                  {(state?.status === "ready" || (state?.status === "loading" && data)) && (
                    <Button variant="ghost" size="sm" className="shrink-0 max-sm:-ml-3" disabled={state.status === "loading"} onClick={() => void explore(area.id, true)}>
                      <RefreshCw className={cn("size-3.5", state.status === "loading" && "animate-spin")} /> Check again
                    </Button>
                  )}
                </div>

                {state?.status === "error" && (
                  <ErrorNotice message={state.error ?? "Could not read the map data."} onRetry={() => void explore(area.id)} />
                )}
                {data?.notices.map((notice) => (
                  <p key={notice} className="rounded-lg bg-warning-soft px-3 py-2 text-[12.5px] leading-snug text-ink">{notice}</p>
                ))}

                {!data && state?.status !== "error" ? (
                  <div className="if-grid-keep grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                    {[0, 1, 2].map((i) => <Skeleton key={i} className="h-60" />)}
                  </div>
                ) : group.length > 0 ? (
                  <>
                    <ul className="if-grid-keep grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                      {shown.map((listing) => (
                        <ListingCard
                          key={listing.key}
                          listing={listing}
                          areaName={area.name}
                          selected={selected?.key === listing.key}
                          onShow={() => {
                            setSelected({ key: listing.key, id: listing.id });
                            scrollTo("area-map", "start");
                          }}
                        />
                      ))}
                    </ul>
                    {group.length > FIRST_SHOWN && (
                      <Button
                        variant="secondary"
                        size="sm"
                        className="self-center"
                        aria-expanded={open}
                        onClick={() => setExpanded((ids) => (open ? ids.filter((i) => i !== area.id) : [...ids, area.id]))}
                      >
                        {open ? "Show fewer" : `Show all ${group.length}`}
                      </Button>
                    )}
                  </>
                ) : data ? (
                  <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-6 py-8 text-center">
                    <SearchX className="size-5 text-muted" />
                    <p className="text-[13.5px] font-medium text-ink">
                      {all.length > 0 ? "Nothing here matches the filter" : state?.status === "reading" ? "Nothing on the map yet" : "No verified places found here"}
                    </p>
                    <p className="max-w-md text-[12.5px] leading-snug text-muted">
                      {all.length > 0
                        ? "Other kinds of places were found around this area."
                        : "Nothing around this point has both an address and a source to check. Try a larger area or the city itself."}
                    </p>
                    {all.length > 0 && <Button variant="secondary" size="sm" onClick={clearFilters}>Show every category</Button>}
                  </div>
                ) : null}
              </section>
            );
          })}
        </Card>
      )}
    </>
  );
}
