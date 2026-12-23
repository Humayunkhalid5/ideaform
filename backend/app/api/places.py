"""Areas of a project on the map: search, current position, and the places around each area."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.projects import current_version, get_owned_project, mark_spec_changed
from app.core.rate_limit import limit_geo, limit_heavy
from app.db.session import get_db
from app.models.project import Project
from app.schemas.places import AreasOut, GeoPlace, PlaceNeeds, PlacesOut, RentalsOut, SuggestOut
from app.services.llm.base import LLMError
from app.services.places import areas as saved
from app.services.places import ecosystem, geocoder, needs, rentals

logger = logging.getLogger(__name__)

router = APIRouter(tags=["places"])

MAX_AREAS = 6
GEOCODER_DOWN = "The free map search is not answering right now. Try again in a moment."


@router.get("/geo/suggest", response_model=SuggestOut, dependencies=[Depends(get_current_user), Depends(limit_geo)])
def suggest(
    q: str = Query(min_length=2, max_length=200),
    final: bool = False,
    lat: float | None = Query(default=None, ge=-90, le=90),
    lon: float | None = Query(default=None, ge=-180, le=180),
) -> SuggestOut:
    near = (lat, lon) if lat is not None and lon is not None else None
    try:
        results, used = geocoder.suggest(q, near=near, final=final)
    except geocoder.GeocoderDown:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, GEOCODER_DOWN) from None
    return SuggestOut(query=q, results=results, geocoder=used)


@router.get("/geo/reverse", response_model=GeoPlace, dependencies=[Depends(get_current_user), Depends(limit_geo)])
def reverse(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)) -> GeoPlace:
    try:
        place = geocoder.reverse(lat, lon)
    except geocoder.GeocoderDown:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, GEOCODER_DOWN) from None
    if place is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No known address at your position. Type the area instead.")
    return place


def placed_project(project: Project = Depends(get_owned_project)) -> Project:
    """A project that works with places. Software is built, not located: it has no map or areas."""
    if not needs.applies(project.category):
        raise HTTPException(status.HTTP_409_CONFLICT, "Software projects do not use a location or a map.")
    return project


def _areas(project: Project) -> list[GeoPlace]:
    return saved.of(project)


def _needs(db: Session, project: Project) -> PlaceNeeds:
    version = current_version(db, project)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This project has no idea text yet.")
    try:
        return needs.needs_for(db, project, version)
    except LLMError as exc:
        # no guess: showing every kind of place is exactly what misleads the founder
        logger.warning("place needs failed: %s", exc)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "IdeaForm could not work out which places this idea needs right now. "
                            "Try again in a minute.") from exc


def _one(areas: list[GeoPlace], area_id: str) -> GeoPlace:
    for area in areas:
        if area.id == area_id:
            return area
    raise HTTPException(status.HTTP_404_NOT_FOUND, "That area is not part of this project.")


def _save(db: Session, project: Project, areas: list[GeoPlace]) -> AreasOut:
    """Store the areas; the first one is the project's location, which the analysis depends on."""
    project.areas = [a.model_dump(mode="json") for a in areas]
    location = areas[0].label if areas else None
    if location != project.location:
        project.location = location
        version = current_version(db, project)
        if version is not None:
            mark_spec_changed(version)
    db.commit()
    return AreasOut(areas=areas, location=project.location)


@router.get("/projects/{project_id}/areas", response_model=AreasOut)
def list_areas(project: Project = Depends(placed_project), db: Session = Depends(get_db)) -> AreasOut:
    """The saved areas. A location typed earlier, or found in the idea, is geocoded on first use."""
    return AreasOut(areas=saved.load(db, project), location=project.location)


@router.post("/projects/{project_id}/areas", response_model=AreasOut, status_code=status.HTTP_201_CREATED)
def add_area(
    place: GeoPlace, project: Project = Depends(placed_project), db: Session = Depends(get_db)
) -> AreasOut:
    areas = _areas(project)
    for known in areas:
        if known.id == place.id or ecosystem.distance_m(known.lat, known.lon, place.lat, place.lon) < 100:
            return AreasOut(areas=areas, location=project.location)  # already there
    if len(areas) >= MAX_AREAS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Compare up to {MAX_AREAS} areas. Remove one to add another.")
    return _save(db, project, [*areas, place])


@router.delete("/projects/{project_id}/areas/{area_id}", response_model=AreasOut)
def remove_area(
    area_id: str, project: Project = Depends(placed_project), db: Session = Depends(get_db)
) -> AreasOut:
    return _save(db, project, [a for a in _areas(project) if a.id != area_id])


@router.post("/projects/{project_id}/areas/{area_id}/main", response_model=AreasOut)
def make_main(
    area_id: str, project: Project = Depends(placed_project), db: Session = Depends(get_db)
) -> AreasOut:
    """Use this area as the project's location (research and the launch plan follow it)."""
    areas = _areas(project)
    chosen = _one(areas, area_id)
    return _save(db, project, [chosen, *(a for a in areas if a.id != area_id)])


@router.get("/projects/{project_id}/areas/{area_id}/places", response_model=PlacesOut,
            dependencies=[Depends(limit_heavy)])
def area_places(
    area_id: str,
    web: bool = False,
    refresh: bool = False,
    project: Project = Depends(placed_project),
    db: Session = Depends(get_db),
) -> PlacesOut:
    """Listings around the area. ``web=true`` also reads the places' own websites (slower)."""
    area = _one(_areas(project), area_id)
    wanted = _needs(db, project)
    # estate agents help whoever rents premises; the other kinds only when this idea has a use for them
    kinds = set(wanted.place_kinds) | ({"rental", "commercial"} if wanted.needs_space else set())
    return ecosystem.places(db, area, web=web, refresh=refresh, kinds=kinds)


@router.get("/projects/{project_id}/areas/{area_id}/rentals", response_model=RentalsOut,
            dependencies=[Depends(limit_heavy)])
def area_rentals(
    area_id: str,
    refresh: bool = False,
    project: Project = Depends(placed_project),
    db: Session = Depends(get_db),
) -> RentalsOut:
    """Property advertised for rent around the area, of the types this idea needs, cheapest first."""
    area = _one(_areas(project), area_id)
    return rentals.rentals(db, area, _needs(db, project), refresh=refresh)


@router.get("/projects/{project_id}/place-needs", response_model=PlaceNeeds)
def place_needs(project: Project = Depends(placed_project), db: Session = Depends(get_db)) -> PlaceNeeds:
    """What kind of place this idea needs, and which kinds it does not."""
    return _needs(db, project)
