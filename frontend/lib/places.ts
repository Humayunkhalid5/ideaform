import { Building2, Factory, GraduationCap, HandCoins, House, KeyRound, Lightbulb, Rocket, Users, type LucideIcon } from "lucide-react";

import type { GeoPlace, PlaceCategory, PlaceListing, Rental, SpaceType } from "./types";

/** One colour token and one icon per category: the map pin, the filter and the card tag match. */
export const PLACE_CATEGORIES: Record<
  PlaceCategory,
  { label: string; one: string; icon: LucideIcon; color: string }
> = {
  space: { label: "Places to rent", one: "Place to rent", icon: House, color: "var(--if-pin-space)" },
  incubator: { label: "Incubators & accelerators", one: "Incubator / accelerator", icon: Rocket, color: "var(--if-pin-incubator)" },
  innovation: { label: "Innovation hubs", one: "Innovation hub", icon: Lightbulb, color: "var(--if-pin-innovation)" },
  coworking: { label: "Coworking", one: "Coworking", icon: Users, color: "var(--if-pin-coworking)" },
  rental: { label: "Rental agents", one: "Rental agent", icon: KeyRound, color: "var(--if-pin-rental)" },
  commercial: { label: "Commercial buildings", one: "Commercial building", icon: Building2, color: "var(--if-pin-commercial)" },
  university: { label: "Universities", one: "University", icon: GraduationCap, color: "var(--if-pin-university)" },
  support: { label: "Support & finance", one: "Support / finance", icon: HandCoins, color: "var(--if-pin-support)" },
  company: { label: "Companies", one: "Company", icon: Factory, color: "var(--if-pin-company)" },
};

export const CATEGORY_ORDER = Object.keys(PLACE_CATEGORIES) as PlaceCategory[];

export const PROOF_LABEL = {
  openstreetmap: "OpenStreetMap entry",
  wikidata: "Wikidata entry",
  website: "Official website",
  advert: "Rent advert",
} as const;

export const SPACE_LABEL: Record<SpaceType, string> = {
  office: "Office",
  shop: "Shop",
  building: "Building",
  warehouse: "Warehouse",
  factory: "Factory",
  house: "House",
  land: "Plot",
};

export const formatRent = (r: Rental) => `${r.currency} ${r.price.toLocaleString("en")}`;

export const formatSize = (sqm: number) =>
  sqm > 0 ? `${sqm.toLocaleString("en")} m² (${Math.round(sqm * 10.764).toLocaleString("en")} sq ft)` : "size not stated";

export function formatDistance(meters: number): string {
  if (meters < 1000) return `${Math.max(10, Math.round(meters / 10) * 10)} m`;
  return `${(meters / 1000).toFixed(1)} km`;
}

/** "Gulberg, Lahore" from "Gulberg, Lahore, Punjab, Pakistan" */
export function shortLabel(area: GeoPlace): string {
  return area.label.split(",").slice(0, 2).join(",").trim() || area.name;
}

/** The same listing can be near two areas, so a pin and a card are found by area and listing. */
export interface PlacedListing extends PlaceListing {
  key: string;
  areaId: string;
}

export const listingKey = (areaId: string, listingId: string) => `${areaId}|${listingId}`;

export const domId = (key: string) => `place-${key.replace(/[^\w-]/g, "_")}`;

/** A rent advert as a map pin; portals place adverts at their locality, so the pin is approximate. */
export function rentalPin(r: Rental, areaId: string, checkedAt: string): PlacedListing {
  return {
    id: r.id, name: `${formatRent(r)} per month`, category: "space", kind: SPACE_LABEL[r.space_type], lat: r.lat, lon: r.lon,
    distance_m: r.distance_m, address: `${SPACE_LABEL[r.space_type]}, ${formatSize(r.area_sqm)}, ${r.locality}`,
    address_source: "listed", approximate: true, phone: "", website: "", opening_hours: "", offers_rent: true,
    proofs: [{ source: "advert", url: r.url, snippet: r.title, checked_at: checkedAt, updated: r.updated }],
    key: listingKey(areaId, r.id), areaId,
  };
}
