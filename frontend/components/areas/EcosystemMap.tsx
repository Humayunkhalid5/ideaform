"use client";

import "leaflet/dist/leaflet.css";

import L from "leaflet";
import { useEffect, useRef, useState } from "react";

import { CATEGORY_ORDER, formatDistance, PLACE_CATEGORIES, PROOF_LABEL, shortLabel, type PlacedListing } from "@/lib/places";
import type { GeoPlace } from "@/lib/types";

/* The standard OpenStreetMap tiles: free, no key, no account. CARTO's Positron and Dark Matter
   now stamp "API key required" on tiles asked for without one, so the calm light and the dark
   look come from a CSS filter on these tiles instead (.if-map in globals.css). */
const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const CREDIT = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors';

export interface MapArea extends GeoPlace {
  number: number;
  radius_m: number | null;
}

/** Entries at the same point (two offices in one tower) stand side by side, about 25 m apart. */
function spread(listings: PlacedListing[]): Map<string, [number, number]> {
  const used = new Map<string, number>();
  const at = new Map<string, [number, number]>();
  for (const item of listings) {
    const point = `${item.lat.toFixed(4)},${item.lon.toFixed(4)}`;
    const n = used.get(point) ?? 0;
    used.set(point, n + 1);
    if (n === 0) {
      at.set(item.id, [item.lat, item.lon]);
      continue;
    }
    const ring = Math.ceil(n / 6);
    const angle = (n * Math.PI) / 3;
    const offset = 0.00023 * ring;
    at.set(item.id, [
      item.lat + offset * Math.sin(angle),
      item.lon + (offset * Math.cos(angle)) / Math.max(0.2, Math.cos((item.lat * Math.PI) / 180)),
    ]);
  }
  return at;
}

function element<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = className;
  if (text) node.textContent = text; // never innerHTML: names and snippets come from other sites
  return node;
}

export default function EcosystemMap({
  areas,
  listings,
  selectedId,
  fitKey,
  onSelect,
  onDetails,
}: {
  areas: MapArea[];
  listings: PlacedListing[];
  selectedId: string | null;
  /** the view is fitted again whenever this changes */
  fitKey: string;
  onSelect: (listing: PlacedListing | null) => void;
  onDetails: (listing: PlacedListing) => void;
}) {
  const [tilesDown, setTilesDown] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  const icons = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const areaLayer = useRef<L.LayerGroup | null>(null);
  const pinLayer = useRef<L.LayerGroup | null>(null);
  const pins = useRef(new Map<string, L.Marker>());
  const rebuilding = useRef(false);
  const callbacks = useRef({ onSelect, onDetails });
  callbacks.current = { onSelect, onDetails };

  // the map itself, once
  useEffect(() => {
    if (!host.current) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const view = L.map(host.current, {
      center: [30, 60],
      zoom: 3,
      zoomControl: false,
      scrollWheelZoom: false, // the page keeps scrolling until somebody clicks into the map
      zoomAnimation: !still,
      fadeAnimation: !still,
      markerZoomAnimation: !still,
    });
    view.on("click focus", () => view.scrollWheelZoom.enable());
    view.on("mouseout", () => view.scrollWheelZoom.disable());
    // zoomed out to a whole city, smaller pins overlap less
    const far = () => host.current?.classList.toggle("is-far", view.getZoom() < 13);
    view.on("zoomend", far);
    L.control.zoom({ position: "bottomleft" }).addTo(view); // out of the way of an open popup
    map.current = view;
    areaLayer.current = L.layerGroup().addTo(view);
    pinLayer.current = L.layerGroup().addTo(view);

    L.tileLayer(TILES, { maxZoom: 19, attribution: CREDIT })
      .on("tileerror", () => setTilesDown(true))
      .on("tileload", () => setTilesDown(false))
      .addTo(view);
    const size = new ResizeObserver(() => view.invalidateSize({ pan: false }));
    size.observe(host.current);
    const known = pins.current;
    return () => {
      size.disconnect();
      rebuilding.current = true;
      view.remove();
      rebuilding.current = false;
      known.clear();
      map.current = null;
    };
  }, []);

  // searched points and how far the search reached
  useEffect(() => {
    const layer = areaLayer.current;
    if (!layer) return;
    layer.clearLayers();
    for (const area of areas) {
      if (area.radius_m) {
        L.circle([area.lat, area.lon], { radius: area.radius_m, className: "if-map-radius", interactive: false }).addTo(layer);
      }
      const dot = element("span", "if-map-area", String(area.number));
      L.marker([area.lat, area.lon], {
        icon: L.divIcon({ className: "", html: dot, iconSize: [26, 26], iconAnchor: [13, 13] }),
        title: area.label,
        alt: `Area ${area.number}: ${area.label}`,
        keyboard: false,
        zIndexOffset: 500,
      })
        .bindTooltip(shortLabel(area), { direction: "top", offset: [0, -12] })
        .addTo(layer);
    }
  }, [areas]);

  // pins
  useEffect(() => {
    const layer = pinLayer.current;
    if (!layer) return;
    rebuilding.current = true; // closing a popup by redrawing is not the user closing it
    layer.clearLayers();
    pins.current.clear();
    rebuilding.current = false;
    const at = spread(listings);
    const popupWidth = Math.min(280, (host.current?.clientWidth ?? 320) - 64);  // whole popup fits on a phone
    for (const item of listings) {
      const category = PLACE_CATEGORIES[item.category];
      const pin = element("span", "if-map-pin");
      pin.style.setProperty("--pin", category.color);
      const glyph = icons.current?.querySelector(`[data-category="${item.category}"] svg`)?.cloneNode(true);
      if (glyph) pin.append(glyph);

      const card = element("div", "if-map-card");
      const tag = element("p", "if-map-tag if-pin-text", category.one);
      tag.style.setProperty("--pin", category.color);
      const proof = item.proofs[0];
      const links = element("p", "if-map-links");
      const source = element("a", "", PROOF_LABEL[proof.source]);
      source.href = proof.url;
      source.target = "_blank";
      source.rel = "noopener noreferrer";
      const details = element("button", "", "Full details");
      details.type = "button";
      details.addEventListener("click", () => callbacks.current.onDetails(item));
      links.append(source, details);
      card.append(
        tag,
        element("p", "if-map-name", item.name),
        element("p", "if-map-line", item.address),
        element("p", "if-map-line", `${item.approximate ? "About " : ""}${formatDistance(item.distance_m)} from the searched point`),
        links,
      );

      const marker = L.marker(at.get(item.id)!, {
        icon: L.divIcon({ className: "", html: pin, iconSize: [30, 38], iconAnchor: [15, 36], popupAnchor: [0, -32] }),
        title: item.name,
        alt: `${category.one}: ${item.name}`,
      }).bindPopup(card, { maxWidth: popupWidth, minWidth: Math.min(220, popupWidth), autoPanPadding: [10, 10] });
      marker.on("popupopen", () => {
        marker.getElement()?.classList.add("is-selected");
        callbacks.current.onSelect(item);
      });
      marker.on("popupclose", () => {
        marker.getElement()?.classList.remove("is-selected");
        if (!rebuilding.current) callbacks.current.onSelect(null);
      });
      marker.addTo(layer);
      pins.current.set(item.id, marker);
    }
  }, [listings]);

  // centre and zoom on what is shown: again for a new area, a new filter, and when data arrives
  useEffect(() => {
    const view = map.current;
    if (!view || areas.length === 0) return;
    const bounds = L.latLngBounds([]);
    for (const area of areas) bounds.extend(L.latLng(area.lat, area.lon).toBounds(1600));
    for (const item of listings) bounds.extend([item.lat, item.lon]);
    view.invalidateSize({ pan: false });
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    view.fitBounds(bounds, { padding: [36, 36], maxZoom: 15, animate: !still });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- fitKey names the moments to refit
  }, [fitKey]);

  // the selected listing's popup (a card below, or a redraw after new data)
  useEffect(() => {
    const view = map.current;
    if (!view) return;
    const marker = selectedId ? pins.current.get(selectedId) : null;
    if (!marker) {
      if (!selectedId) view.closePopup();
      return;
    }
    if (marker.isPopupOpen()) return;
    const zoom = Math.max(view.getZoom(), 14);
    if (!view.getBounds().pad(-0.1).contains(marker.getLatLng()) || zoom !== view.getZoom()) {
      view.setView(marker.getLatLng(), zoom, { animate: false });
    }
    marker.openPopup();
  }, [selectedId, listings]);

  return (
    <div className="relative isolate z-0 overflow-hidden rounded-lg border border-line">
      <div ref={icons} hidden>
        {CATEGORY_ORDER.map((key) => {
          const Icon = PLACE_CATEGORIES[key].icon;
          return (
            <span key={key} data-category={key}>
              <Icon />
            </span>
          );
        })}
      </div>
      <div ref={host} role="region" aria-label="Map of the selected areas and the places found" className="if-map h-[320px] w-full sm:h-[440px]" />
      {tilesDown && (
        <p role="status" className="absolute inset-x-0 bottom-6 z-[1000] mx-auto w-fit max-w-[90%] rounded-lg border border-line bg-surface px-3 py-1.5 text-[12px] text-muted">
          The map background is not loading. The pins are still in the right place.
        </p>
      )}
    </div>
  );
}
