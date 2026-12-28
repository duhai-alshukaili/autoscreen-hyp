"""Load the reference tables the cross-check needs from config/reference/."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import Field, model_validator

from autoscreen.models import AutoScreenModel, DegreeReading, DocType, PageType, PageValues
from autoscreen.normalize.text import english_test_name, fold_alefs, holds, plain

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
    award: Pages  # prove that a degree was awarded; a transcript alone does not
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
    english_names: dict[str, tuple[str, ...]] = Field(default_factory=dict)  # test -> forms

    def english_test(self, printed: str) -> str | None:
        """Which English test a printed name means, such as PTE for "PTE Academic"."""
        name = english_test_name(printed)
        forms_of = {"IELTS": ("IELTS",), "TOEFL": ("TOEFL",), **self.english_names}
        found = {
            test
            for test, forms in forms_of.items()
            if any(len(plain(f)) <= len(name) and holds(plain(f), name) for f in forms)
        }
        return found.pop() if len(found) == 1 else None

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
    english = folder / "english_equivalents.yaml"  # may still be missing
    names = (_yaml(folder, english.name) or {}).get("names") if english.is_file() else None
    return Reference(
        english_names=names or {},
        label_words={f: tuple(_key(w) for w in ws) for f, ws in words.items()},
        countries=_yaml(folder, "countries.yaml")["countries"],
        sources=_yaml(folder, "field_sources.yaml"),
        slot_types=_yaml(folder, "slot_types.yaml"),
        degree_classes=frozenset(plain(c) for c in (*classes["en"], *classes["ar"])),
    )
