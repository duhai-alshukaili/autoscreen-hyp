"""Load config/announcements/<id>.yaml. Phase 5 adds the rules to these files."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from pydantic import Field

from autoscreen.models import AutoScreenModel, DocType, JobType, Route

DEFAULT_ANNOUNCEMENT_DIR = Path("config/announcements")


class Requirement(AutoScreenModel):
    """One line of the document checklist."""

    name: str
    any_of: tuple[DocType, ...] = Field(min_length=1)
    accept_equivalency: bool = False  # an equivalency decision for that degree also counts
    job_types: tuple[JobType, ...] = ()  # empty: all
    note: str = ""


class Announcement(AutoScreenModel):
    announcement_id: str
    route: Route
    announcement_date: date
    application_open: date | None
    application_close: date | None
    source_document: str
    required_documents: tuple[Requirement, ...] = Field(min_length=1)


def load_announcement(route: Route, folder: Path = DEFAULT_ANNOUNCEMENT_DIR) -> Announcement:
    """The one announcement for a route. None or several is an error, never a silent choice."""
    found = []
    for path in sorted(folder.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data.get("route") == route.value:
            found.append(Announcement.model_validate(data))
    if len(found) != 1:
        raise ValueError(f"{len(found)} announcement files for {route.value}; one is needed")
    return found[0]
