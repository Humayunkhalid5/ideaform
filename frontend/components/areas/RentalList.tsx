"use client";

import { AlertTriangle, BadgeCheck, ExternalLink, MapPinned, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button, buttonStyles } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { domId, formatDistance, formatRent, formatSize, listingKey, SPACE_LABEL } from "@/lib/places";
import type { GeoPlace, PlaceNeeds, Rental, RentalsResponse } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

const FIRST_SHOWN = 8;
type Sort = "low" | "high" | "near";

const ORDER: Record<Sort, (a: Rental, b: Rental) => number> = {
  low: (a, b) => a.price - b.price || a.distance_m - b.distance_m,
  high: (a, b) => b.price - a.price || a.distance_m - b.distance_m,
  near: (a, b) => a.distance_m - b.distance_m || a.price - b.price,
};

/** Rents advertised around one area: the best value first, then every price from low to high. */
export function RentalList({
  area,
  needs,
  data,
  loading,
  error,
  selectedKey,
  onShow,
  onRefresh,
}: {
  area: GeoPlace;
  needs: PlaceNeeds;
  data?: RentalsResponse;
  loading: boolean;
  error?: string;
  selectedKey: string | null;
  onShow: (rental: Rental) => void;
  onRefresh: () => void;
}) {
  const [sort, setSort] = useState<Sort>("low");
  const [everySize, setEverySize] = useState(false);
  const [open, setOpen] = useState(false);

  const all = useMemo(() => data?.listings ?? [], [data]);
  const fitting = useMemo(() => all.filter((r) => r.size_fits), [all]);
  const best = all.find((r) => r.best_value);
  const pool = everySize || fitting.length === 0 ? all : fitting;
  const rows = useMemo(() => [...pool].sort(ORDER[sort]), [pool, sort]);
  // a pin can point at a row that is filtered out or folded away
  const picked = all.find((r) => listingKey(area.id, r.id) === selectedKey);
  const shown = open ? rows : rows.slice(0, FIRST_SHOWN);
  const visible = picked && !shown.includes(picked) ? [picked, ...shown] : shown;
  const prices = pool.map((r) => r.price);
  const currency = all[0]?.currency ?? "";

  const chip = "inline-flex h-9 items-center gap-1.5 rounded-full border px-3 text-[12.5px] font-medium transition-colors";

  return (
    <section aria-label={`Places to rent near ${area.name}`} className="flex flex-col gap-4 border-t border-line pt-5">
      <div className="flex flex-col items-start gap-2 sm:flex-row sm:justify-between">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h4 className="t-sub break-words text-ink">{area.label}</h4>
          <p className="text-[12.5px] leading-snug text-muted" aria-live="polite">
            {data?.status === "ok" && all.length > 0
              ? `${all.length} adverts within ${formatDistance(data.radius_m)}, the nearest ones of ${data.advertised.toLocaleString("en")} on ${data.source} for ${data.city} · read ${formatDate(data.checked_at)}`
              : loading
                ? "Reading today's rent adverts around this area. This can take up to a minute…"
                : ""}
          </p>
        </div>
        {data && data.status !== "no_source" && (
          <Button variant="ghost" size="sm" className="shrink-0 max-sm:-ml-3" disabled={loading} onClick={onRefresh}>
            <RefreshCw className={cn("size-3.5", loading && "animate-spin")} /> Check again
          </Button>
        )}
      </div>

      {error && !loading && (
        <p role="alert" className="rounded-lg bg-warning-soft px-3 py-2 text-[12.5px] leading-snug text-ink">{error}</p>
      )}
      {!data && loading && <Skeleton className="h-64" />}

      {data?.status === "no_source" && (
        <p className="rounded-lg bg-surface-soft px-3.5 py-3 text-[13px] leading-snug text-ink">
          No source of advertised rents can be read for this location yet, so no prices are shown. Rental agents near it are listed below when the map knows them.
        </p>
      )}
      {data?.status === "busy" && (
        <p className="rounded-lg bg-warning-soft px-3.5 py-3 text-[13px] leading-snug text-ink">
          {data.source} did not answer, so no rents are shown. Check again in a few minutes.
        </p>
      )}
      {data?.status === "ok" && all.length === 0 && (
        <p className="rounded-lg bg-surface-soft px-3.5 py-3 text-[13px] leading-snug text-ink">
          Nothing of this kind is advertised within {formatDistance(data.radius_m)} right now. Try a nearby area.
        </p>
      )}

      {best && (
        <div className="flex flex-col gap-3 rounded-lg bg-primary-soft p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 flex-col gap-1">
            <p className="flex items-center gap-1.5 text-[12px] font-medium text-primary">
              <BadgeCheck className="size-3.5" /> Best value, used in your plan
            </p>
            <p className="text-[18px] font-semibold text-ink">
              {formatRent(best)} <span className="text-[13px] font-normal text-muted">per month</span>
            </p>
            <p className="text-[13px] leading-snug break-words text-ink">
              {best.title} · {best.locality} · {formatSize(best.area_sqm)}
            </p>
            <p className="text-[12.5px] leading-snug text-muted">
              {best.reason.charAt(0).toUpperCase() + best.reason.slice(1)}.
            </p>
          </div>
          <a href={best.url} target="_blank" rel="noopener noreferrer" className={cn(buttonStyles("secondary", "sm"), "shrink-0 self-start sm:self-center")}>
            Open the advert <ExternalLink className="size-3.5" />
          </a>
        </div>
      )}

      {all.length > 0 && data && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {fitting.length > 0 && fitting.length < all.length && (
              <div role="group" aria-label="Filter by size" className="flex flex-wrap gap-2">
                {[false, true].map((every) => (
                  <button
                    key={String(every)}
                    type="button"
                    aria-pressed={everySize === every}
                    onClick={() => setEverySize(every)}
                    className={cn(chip, everySize === every ? "border-primary/40 bg-primary-soft text-primary" : "border-line bg-surface text-muted hover:bg-surface-soft hover:text-ink")}
                  >
                    {every ? "Every size" : `Right size, ${needs.min_area_sqm} to ${needs.max_area_sqm} m²`}
                    <span className="font-mono text-[11.5px]">{every ? all.length : fitting.length}</span>
                  </button>
                ))}
              </div>
            )}
            <label className="flex items-center gap-2 text-[12.5px] text-muted sm:ml-auto">
              Order
              <Select value={sort} onChange={(event) => setSort(event.target.value as Sort)} className="h-9 w-auto !py-0 text-[12.5px]">
                <option value="low">Lowest rent first</option>
                <option value="high">Highest rent first</option>
                <option value="near">Nearest first</option>
              </Select>
            </label>
          </div>
          <p className="text-[13px] text-ink">
            Asking rents run from <strong className="font-semibold">{currency} {Math.min(...prices).toLocaleString("en")}</strong> to{" "}
            <strong className="font-semibold">{currency} {Math.max(...prices).toLocaleString("en")}</strong> per month.
          </p>

          <ul className="flex flex-col divide-y divide-line border-y border-line">
            {visible.map((r) => {
              const key = listingKey(area.id, r.id);
              return (
                <li
                  key={r.id}
                  id={domId(key)}
                  aria-current={selectedKey === key || undefined}
                  className={cn(
                    "grid scroll-mt-24 gap-x-4 gap-y-1 px-2 py-3 transition-colors sm:grid-cols-[170px_minmax(0,1fr)_auto] sm:items-center",
                    selectedKey === key && "bg-primary-soft",
                  )}
                >
                  <p className="text-[14.5px] font-semibold tabular text-ink">
                    {formatRent(r)}
                    <span className="block text-[12px] font-normal text-muted">{formatSize(r.area_sqm)}</span>
                  </p>
                  <div className="flex min-w-0 flex-col gap-1">
                    <p className="text-[13.5px] leading-snug break-words text-ink">{r.title}</p>
                    <p className="text-[12px] leading-snug text-muted">
                      {SPACE_LABEL[r.space_type]} · {r.locality} · about {formatDistance(r.distance_m)}
                      {r.updated ? ` · updated ${formatDate(r.updated)}` : ""}
                    </p>
                    {(r.best_value || r.price_check) && (
                      <div className="flex flex-wrap gap-1.5">
                        {r.best_value && <Badge tone="primary">Used in your plan</Badge>}
                        {r.price_check && (
                          <Badge tone="warning"><AlertTriangle className="size-3" /> Unusually low, ask why</Badge>
                        )}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-4 text-[12.5px] font-medium text-primary">
                    <button type="button" onClick={() => onShow(r)} className="inline-flex items-center gap-1.5 hover:underline">
                      <MapPinned className="size-3.5" /> Map
                    </button>
                    <a href={r.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 hover:underline">
                      Advert <ExternalLink className="size-3.5" />
                    </a>
                  </div>
                </li>
              );
            })}
          </ul>
          <div className="flex flex-wrap items-center justify-between gap-3">
            {rows.length > FIRST_SHOWN ? (
              <Button variant="secondary" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
                {open ? "Show fewer" : `Show all ${rows.length}`}
              </Button>
            ) : <span />}
            <p className="flex flex-wrap gap-x-3 text-[12.5px] text-muted">
              {Object.entries(data.more_url).map(([type, url]) => (
                <a key={type} href={url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 hover:text-ink">
                  Every {SPACE_LABEL[type as Rental["space_type"]].toLowerCase()} in {data.city} <ExternalLink className="size-3" />
                </a>
              ))}
            </p>
          </div>
        </>
      )}
    </section>
  );
}
