"use client";

import { BadgeCheck, Clock, ExternalLink, Globe, KeyRound, MapPin, MapPinned, Phone } from "lucide-react";

import type { CSSProperties } from "react";

import { Badge } from "@/components/ui/badge";
import { domId, formatDistance, PLACE_CATEGORIES, PROOF_LABEL, type PlacedListing } from "@/lib/places";
import type { PlaceCategory } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

export function CategoryTag({ category, text }: { category: PlaceCategory; text?: string }) {
  const { icon: Icon, one, color } = PLACE_CATEGORIES[category];
  return (
    <span className="if-pin-text inline-flex min-w-0 items-center gap-1.5 text-[12px] font-medium" style={{ "--pin": color } as CSSProperties}>
      <Icon className="size-3.5 shrink-0" />
      <span className="truncate">{text ?? one}</span>
    </span>
  );
}

/** One verified place: what it is, where, how far, and the words its source uses. */
export function ListingCard({
  listing,
  areaName,
  selected,
  onShow,
}: {
  listing: PlacedListing;
  areaName: string;
  selected: boolean;
  onShow: () => void;
}) {
  const { one } = PLACE_CATEGORIES[listing.category];
  return (
    <li
      id={domId(listing.key)}
      aria-current={selected || undefined}
      className={cn(
        "flex min-w-0 scroll-mt-24 flex-col gap-2.5 rounded-lg border bg-surface p-4 transition-[border-color,box-shadow] duration-200",
        selected ? "border-primary ring-4 ring-primary/15" : "border-line",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <CategoryTag category={listing.category} />
        <span className="shrink-0 font-mono text-[12px] tabular text-muted" title={`Distance from the searched point in ${areaName}`}>
          {listing.approximate && "about "}
          {formatDistance(listing.distance_m)}
        </span>
      </div>

      <div className="flex flex-col gap-1">
        <h4 className="text-[14.5px] leading-snug font-semibold break-words text-ink">{listing.name}</h4>
        <p className="flex items-start gap-1.5 text-[13px] leading-snug text-ink/85">
          <MapPin className="mt-0.5 size-3.5 shrink-0 text-muted" />
          <span className="min-w-0 break-words">{listing.address}</span>
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone="neutral">{areaName}</Badge>
        {listing.kind !== one && <Badge tone="neutral">{listing.kind}</Badge>}
        {listing.offers_rent && (
          <Badge tone="success">
            <KeyRound className="size-3" /> Space to rent
          </Badge>
        )}
      </div>

      {(listing.phone || listing.opening_hours || listing.website) && (
        <div className="flex flex-col gap-1 text-[12.5px] text-muted">
          {listing.phone && (
            <a href={`tel:${listing.phone.split(/[;,]/)[0].replace(/[^\d+]/g, "")}`} className="flex items-center gap-1.5 hover:text-ink">
              <Phone className="size-3.5 shrink-0" /> <span className="truncate">{listing.phone}</span>
            </a>
          )}
          {listing.opening_hours && (
            <p className="flex items-center gap-1.5">
              <Clock className="size-3.5 shrink-0" /> <span className="truncate" title={listing.opening_hours}>{listing.opening_hours}</span>
            </p>
          )}
          {listing.website && (
            <a href={listing.website} target="_blank" rel="noopener noreferrer" className="flex items-center gap-1.5 hover:text-ink">
              <Globe className="size-3.5 shrink-0" />
              <span className="truncate">{listing.website.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}</span>
            </a>
          )}
        </div>
      )}

      <ul className="mt-auto flex flex-col gap-2 border-t border-line pt-2.5" aria-label="Proof">
        {listing.proofs.map((proof) => (
          <li key={proof.url} className="flex flex-col gap-0.5 text-[12px] leading-snug">
            <a
              href={proof.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 self-start font-medium text-primary hover:underline"
            >
              <BadgeCheck className="size-3.5 text-success" /> {PROOF_LABEL[proof.source]} <ExternalLink className="size-3" />
            </a>
            <q className="line-clamp-3 break-words text-muted" title={proof.snippet}>{proof.snippet}</q>
            <span className="text-[11px] text-muted">
              {proof.updated ? `Entry edited ${formatDate(proof.updated)} · ` : ""}Read {formatDate(proof.checked_at)}
            </span>
          </li>
        ))}
      </ul>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={onShow}
          className="inline-flex items-center gap-1.5 rounded-md text-[12.5px] font-medium text-primary hover:underline"
        >
          <MapPinned className="size-3.5" /> Show on map
        </button>
        {(listing.approximate || listing.address_source === "mapped") && (
          <span className="text-[11px] text-muted">
            {listing.approximate ? "Pin placed from its street or sector" : "Address from its map position"}
          </span>
        )}
      </div>
    </li>
  );
}
