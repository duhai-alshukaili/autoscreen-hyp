"""The readings CSV: one row per file, page, role and field. It holds applicant data.

Spec: docs/specs/06-evaluation.md. An empty ``raw`` is a null the reader stated. A reading that
failed has a single row whose field is READ_FAILED, so the two are never confused.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

from autoscreen.models import (
    DegreeReading,
    EmploymentReading,
    EnglishTestReading,
    EquivalencyReading,
    PageReading,
    ReadValue,
)

READ_FAILED = "READ_FAILED"

PERSON = ("holder_name_en", "holder_name_ar", "civil_id_number", "date_of_birth", "nationality")
DEGREE_VALUES = tuple(f for f in DegreeReading.model_fields if f != "degree_level")
GROUPS = {
    "english_test": tuple(EnglishTestReading.model_fields),
    "equivalency": tuple(EquivalencyReading.model_fields),
    "employment": tuple(EmploymentReading.model_fields),
}


class Row(NamedTuple):
    file: str
    page: int
    role: str
    route: str
    field: str
    degree_index: str  # from 1, in the reader's order; empty for other fields
    raw: str
    label: str
    flags: str


COLUMNS = Row._fields

# Every field that has at most one value on a page, or in one degree entry.
SINGLE_FIELDS = frozenset(
    {
        *("doc_type", "degree_level"),
        *PERSON,
        *DEGREE_VALUES,
        *(f"{group}.{name}" for group, names in GROUPS.items() for name in names),
    }
)
DEGREE_FIELDS = frozenset({"degree_level", *DEGREE_VALUES})


def rows_of(file: str, reading: PageReading, flags: Iterable[str]) -> list[Row]:
    joined = " ".join(sorted(flags))
    rows: list[Row] = []

    def add(field: str, value: ReadValue | None, index: str = "") -> None:
        raw, label = (value.raw or "", value.label or "") if value else ("", "")
        rows.append(
            Row(
                *(file, reading.page, reading.role.value, reading.route.value),
                *(field, index, raw, label, joined),
            )
        )

    values = reading.values
    if values is None:
        add(READ_FAILED, None)
        return rows
    add("doc_type", ReadValue(raw=values.doc_type.value, label=None))
    for name in PERSON:
        add(name, getattr(values, name))
    for number in values.other_id_numbers:
        if number.raw:
            add("other_id_numbers", number)
    for line in values.mrz_lines:
        add("mrz_lines", ReadValue(raw=line, label=None))
    for n, entry in enumerate(values.degrees, start=1):
        level = entry.degree_level
        add("degree_level", ReadValue(raw=level.value, label=None) if level else None, str(n))
        for name in DEGREE_VALUES:
            add(name, getattr(entry, name), str(n))
    if not values.degrees:
        for name in ("degree_level", *DEGREE_VALUES):
            add(name, None)
    for group, names in GROUPS.items():
        part = getattr(values, group)
        for name in names:
            add(f"{group}.{name}", getattr(part, name) if part else None)
    return rows


def write_rows(path: Path, rows: Sequence[Row]) -> None:
    """Never overwrites. The byte order mark lets Excel show Arabic."""
    with path.open("x", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        writer.writerows(rows)


def load_rows(path: Path) -> list[Row]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError("not a readings file written by autoscreen read")
        return [Row(r.pop("file"), int(r.pop("page")), **r) for r in reader]
