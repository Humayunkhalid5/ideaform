"""Areas, geocoding suggestions and the places found around an area."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

PlaceCategory = Literal[
    "incubator", "innovation", "coworking", "rental", "commercial", "university", "support", "company"
]


class GeoPlace(BaseModel):
    """One geocoder result: what the search box suggests and what an area is made of."""

    id: str = Field(min_length=1, max_length=40)  # "R123" (OpenStreetMap type + id) or "@lat,lon"
    name: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=200)  # "Gulberg, Lahore, Punjab, Pakistan"
    kind: str = Field(default="place", max_length=40)  # district, city, street...
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    # south, north, west, east: the area's own extent when the geocoder knows it
    bbox: tuple[float, float, float, float] | None = None
    origin: Literal["search", "device", "saved"] = "search"


class SuggestOut(BaseModel):
    query: str
    results: list[GeoPlace] = Field(default_factory=list)
    geocoder: str = ""


class AreasOut(BaseModel):
    areas: list[GeoPlace] = Field(default_factory=list)
    location: str | None = None


class Proof(BaseModel):
    """Where a listing was read and the words found there, copied and never written by a model."""

    source: Literal["openstreetmap", "wikidata", "website"]
    url: str
    snippet: str
    checked_at: datetime
    updated: str | None = None  # last edit of the map entry, YYYY-MM-DD


class Listing(BaseModel):
    id: str
    name: str
    category: PlaceCategory
    kind: str  # "Coworking space", "Real estate agent"...
    lat: float
    lon: float
    distance_m: int
    address: str
    address_source: Literal["listed", "mapped"]  # written on the entry, or from its map position
    approximate: bool = False  # placed from a page's address, not a mapped point
    phone: str = ""
    website: str = ""
    opening_hours: str = ""
    offers_rent: bool = False  # only when a source itself says space can be rented
    proofs: list[Proof] = Field(min_length=1)


class PlacesOut(BaseModel):
    area_id: str
    radius_m: int  # offices, companies, universities
    wide_radius_m: int  # scarce ones: coworking, incubators, innovation hubs
    listings: list[Listing] = Field(default_factory=list)
    excluded: int = 0  # found, but left out: no usable address or proof
    capped: int = 0  # more of the same category, farther away
    more_in: list[PlaceCategory] = Field(default_factory=list)  # the categories with capped ones
    websites_checked: bool = False
    websites_read: int = 0
    partial: bool = False  # a main source did not answer: shown, but not kept
    pending: bool = False  # operators' pages are still being read: ask again for the rest
    notices: list[str] = Field(default_factory=list)
    fetched_at: datetime
