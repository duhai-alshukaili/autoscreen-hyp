"""Load the reference tables the cross-check needs from config/reference/."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import Field, model_validator

from autoscreen.models import AutoScreenModel, DegreeReading, DocType, PageType, PageValues
from autoscreen.normalize.text import fold_alefs, plain

DEFAULT_REFERENCE_DIR = Path("config/reference")
Pages = tuple[PageType, ...]


class Country(AutoScreenModel):
    code: str = Field(pattern=r"^[A-Z]{2}$")
    code3: str = Field(pattern=r"^[A-Z]{3}$")
    forms: tuple[str, ...] = Field(min_length=1)


class FieldSources(AutoScreenModel):
    person: dict[str, Pages]
    degree: dict[str, Pages]
    english_test: Pages
    employment: Pages
    name_checked: Pages

    @model_validator(mode="after")
    def _known_fields(self) -> Self:
        unknown = set(self.person) - set(PageValues.model_fields)
        unknown |= set(self.degree) - set(DegreeReading.model_fields) - {"default"}
        if unknown or "default" not in self.degree:
            raise ValueError(f"unknown fields {sorted(unknown)}, or no default for degrees")
        return self

    def for_degree(self, field: str) -> Pages:
        return self.degree.get(field, self.degree["default"])


class Reference(AutoScreenModel):
    label_words: dict[str, tuple[str, ...]]  # already in plain form
    countries: tuple[Country, ...]
    sources: FieldSources
    slot_types: dict[str, tuple[DocType, ...]]
    degree_classes: frozenset[str]  # already in plain form

    def country(self, printed: str) -> str | None:
        """Two-letter code, or None when the table does not hold this form."""
        wanted = _key(printed)
        for c in self.countries:
            if wanted in {_key(f) for f in c.forms}:
                return c.code
        return None

    def country_of_code3(self, code3: str) -> str | None:
        return next((c.code for c in self.countries if c.code3 == code3), None)


def _key(text: str) -> str:
    return fold_alefs(plain(text))


def _yaml(folder: Path, name: str) -> Any:
    return yaml.safe_load((folder / name).read_text(encoding="utf-8"))


def load_reference(folder: Path = DEFAULT_REFERENCE_DIR) -> Reference:
    classes = _yaml(folder, "degree_classes.yaml")
    words = _yaml(folder, "label_words.yaml")
    return Reference(
        label_words={f: tuple(_key(w) for w in ws) for f, ws in words.items()},
        countries=_yaml(folder, "countries.yaml")["countries"],
        sources=_yaml(folder, "field_sources.yaml"),
        slot_types=_yaml(folder, "slot_types.yaml"),
        degree_classes=frozenset(plain(c) for c in (*classes["en"], *classes["ar"])),
    )
