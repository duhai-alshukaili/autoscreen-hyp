"""Load and validate config/announcements/<id>.yaml: one announcement, its documents and rules."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import Field, model_validator

from autoscreen.models import AutoScreenModel, DocType, JobType, Route
from autoscreen.rules.checks import read_params

DEFAULT_ANNOUNCEMENT_DIR = Path("config/announcements")


class Requirement(AutoScreenModel):
    """One line of the document checklist."""

    name: str
    any_of: tuple[DocType, ...] = Field(min_length=1)
    accept_equivalency: bool = False  # an equivalency decision for that degree also counts
    job_types: tuple[JobType, ...] = ()  # empty: all
    note: str = ""


class Scope(StrEnum):
    SCREEN = "screen"
    NOT_ASSESSED = "not_assessed"  # documents cannot establish it


class Weight(StrEnum):
    HARD = "hard"
    ADVISORY = "advisory"  # shown, but never changes the classification


class Rule(AutoScreenModel):
    id: str = Field(pattern=r"^[A-Z]+(-[A-Z]+)+$")
    title: str
    criterion_text: str  # quoted from the announcement, or the decision named in ``source``
    source: str = "announcement"
    scope: Scope = Scope.SCREEN
    severity: Weight = Weight.HARD
    job_types: tuple[JobType, ...] = ()  # empty: all
    check: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    note: str = ""

    @model_validator(mode="after")
    def _check_exists(self) -> Self:
        if self.scope is Scope.NOT_ASSESSED:
            if self.check or self.params:
                raise ValueError(f"{self.id} is not assessed, so it has no check")
        elif self.check is None:
            raise ValueError(f"{self.id} needs a check")
        else:
            read_params(self.check, self.params)
        return self


class Announcement(AutoScreenModel):
    announcement_id: str
    route: Route
    version: str
    announcement_date: date
    application_open: date | None
    application_close: date | None
    source_document: str
    job_types: tuple[JobType, ...] = Field(min_length=1)
    required_documents: tuple[Requirement, ...] = Field(min_length=1)
    rules: tuple[Rule, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [r.id for r in self.rules]
        if len(set(ids)) < len(ids):
            raise ValueError("a rule ID is used twice")
        named = [r.job_types for r in self.rules] + [d.job_types for d in self.required_documents]
        for job_types in named:
            if not set(job_types) <= set(self.job_types):
                raise ValueError("a rule or document names a job type that is not listed")
        return self


def announcement_files(folder: Path = DEFAULT_ANNOUNCEMENT_DIR) -> list[Path]:
    """Files named *TEMPLATE* are never used."""
    return [p for p in sorted(folder.glob("*.yaml")) if "TEMPLATE" not in p.name]


def load_announcement(route: Route, folder: Path = DEFAULT_ANNOUNCEMENT_DIR) -> Announcement:
    """The one announcement for a route. None or several is an error, never a silent choice."""
    found = []
    for path in announcement_files(folder):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data.get("route") == route.value:
            found.append(Announcement.model_validate(data))
    if len(found) != 1:
        raise ValueError(f"{len(found)} announcement files for {route.value}; one is needed")
    return found[0]
