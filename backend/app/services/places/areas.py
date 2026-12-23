"""The areas saved on a project; the first one is its location."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.project import Project
from app.schemas.places import GeoPlace
from app.services.places import geocoder


def of(project: Project) -> list[GeoPlace]:
    return [GeoPlace.model_validate(a) for a in project.areas or []]


def load(db: Session, project: Project) -> list[GeoPlace]:
    """The saved areas. A location typed earlier, or found in the idea, is geocoded on first use."""
    areas = of(project)
    location = (project.location or "").strip()
    changed = bool(areas) and areas[0].label != location  # edited outside the map
    if location and (not areas or changed):
        try:
            found, _ = geocoder.suggest(location, limit=3, final=True)
        except geocoder.GeocoderDown:
            return areas
        first = location.split(",")[0].strip().lower()
        match = next((p for p in found if first in p.label.lower()), None)
        if match:
            # the user's own words stay the label, so the project's location does not change
            main = match.model_copy(update={"label": location[:200], "origin": "saved"})
            areas = [main, *(a for a in areas[1:] if a.id != main.id)]
            project.areas = [a.model_dump(mode="json") for a in areas]
            db.commit()
    return areas
