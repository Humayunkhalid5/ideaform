"""Areas of a project on the map: search, current position, and the places around each area."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.projects import current_version, get_owned_project, mark_spec_changed
from app.core.rate_limit import limit_geo, limit_heavy
from app.db.session import get_db
from app.models.project import Project
from app.schemas.places import AreasOut, GeoPlace, PlacesOut, SuggestOut
from app.services.places import ecosystem, geocoder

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


def _areas(project: Project) -> list[GeoPlace]:
    return [GeoPlace.model_validate(a) for a in project.areas or []]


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
def list_areas(project: Project = Depends(get_owned_project), db: Session = Depends(get_db)) -> AreasOut:
    """The saved areas. A location typed earlier, or found in the idea, is geocoded on first use."""
    areas = _areas(project)
    location = (project.location or "").strip()
    changed = bool(areas) and areas[0].label != location  # edited outside the map
    if location and (not areas or changed):
        try:
            found, _ = geocoder.suggest(location, limit=3, final=True)
        except geocoder.GeocoderDown:
            return AreasOut(areas=areas, location=project.location)
        first = location.split(",")[0].strip().lower()
        match = next((p for p in found if first in p.label.lower()), None)
        if match:
            # the user's own words stay the label, so the project's location does not change
            main = match.model_copy(update={"label": location[:200], "origin": "saved"})
            areas = [main, *(a for a in areas[1:] if a.id != main.id)]
            project.areas = [a.model_dump(mode="json") for a in areas]
            db.commit()
    return AreasOut(areas=areas, location=project.location)


@router.post("/projects/{project_id}/areas", response_model=AreasOut, status_code=status.HTTP_201_CREATED)
def add_area(
    place: GeoPlace, project: Project = Depends(get_owned_project), db: Session = Depends(get_db)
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
    area_id: str, project: Project = Depends(get_owned_project), db: Session = Depends(get_db)
) -> AreasOut:
    return _save(db, project, [a for a in _areas(project) if a.id != area_id])


@router.post("/projects/{project_id}/areas/{area_id}/main", response_model=AreasOut)
def make_main(
    area_id: str, project: Project = Depends(get_owned_project), db: Session = Depends(get_db)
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
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> PlacesOut:
    """Listings around the area. ``web=true`` also reads the places' own websites (slower)."""
    return ecosystem.places(db, _one(_areas(project), area_id), web=web, refresh=refresh)
