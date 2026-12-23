"""Areas, geocoding suggestions and the places found around an area."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

PlaceCategory = Literal[
    "incubator", "innovation", "coworking", "rental", "commercial", "university", "support", "company"
]

SpaceType = Literal["office", "shop", "building", "warehouse", "factory", "house", "land"]
SupportPlace = Literal["incubator", "innovation", "coworking", "university", "support", "company"]


class PlaceNeeds(BaseModel):
    """What kind of place an idea needs (``services/places/needs.py``)."""

    needs_space: bool
    summary: str = Field(default="", max_length=400)
    not_needed: str = Field(default="", max_length=400)
    space_types: list[SpaceType] = Field(default_factory=list, max_length=7)
    min_area_sqm: int = Field(default=0, ge=0, le=100_000)
    max_area_sqm: int = Field(default=0, ge=0, le=100_000)
    must_have: list[str] = Field(default_factory=list, max_length=8)
    place_kinds: list[SupportPlace] = Field(default_factory=list, max_length=6)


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
    excluded_by: dict[str, int] = Field(default_factory=dict)  # the same, per category
    capped: int = 0  # more of the same category, farther away
    capped_by: dict[str, int] = Field(default_factory=dict)
    more_in: list[PlaceCategory] = Field(default_factory=list)  # the categories with capped ones
    websites_checked: bool = False
    websites_read: int = 0
    partial: bool = False  # a main source did not answer: shown, but not kept
    pending: bool = False  # operators' pages are still being read: ask again for the rest
    notices: list[str] = Field(default_factory=list)
    fetched_at: datetime


class Rental(BaseModel):
    """One advertised property, with the facts its advert states. No advertiser's name or number."""

    id: str
    title: str
    space_type: SpaceType
    price: int  # asking rent per month
    currency: str
    area_sqm: int = 0  # 0: not stated
    locality: str
    lat: float
    lon: float
    distance_m: int
    url: str
    updated: str | None = None  # last change of the advert, YYYY-MM-DD
    size_fits: bool = True  # False: outside the size this idea needs, or not stated
    price_check: bool = False  # far below similar adverts: likely a mistake or a part of the property
    best_value: bool = False  # the one the plan uses
    reason: str = ""  # why it is the best value


class RentalsOut(BaseModel):
    area_id: str
    # none: this idea needs no premises; no_source: no readable rent source for this place;
    # busy: the source did not answer
    status: Literal["ok", "none", "no_source", "busy"] = "ok"
    source: str = ""
    city: str = ""
    listings: list[Rental] = Field(default_factory=list)  # cheapest first
    radius_m: int = 0
    advertised: int = 0  # how many the source has for the whole city
    read: int = 0  # how many of them were read
    more_url: dict[str, str] = Field(default_factory=dict)  # per space type: the source's own full list
    checked_at: datetime
