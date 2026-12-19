import { Building2, Factory, GraduationCap, HandCoins, KeyRound, Lightbulb, Rocket, Users, type LucideIcon } from "lucide-react";

import type { GeoPlace, PlaceCategory, PlaceListing } from "./types";

/** One colour token and one icon per category: the map pin, the filter and the card tag match. */
export const PLACE_CATEGORIES: Record<
  PlaceCategory,
  { label: string; one: string; icon: LucideIcon; color: string }
> = {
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
} as const;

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
