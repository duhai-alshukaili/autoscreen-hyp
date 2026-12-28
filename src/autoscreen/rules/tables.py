"""The reference tables that only the rules use, from config/reference/.

A table that nobody has supplied yet is None, and a rule that needs it gives UNKNOWN. It is never
an error and never an empty list, which would read as "nothing qualifies".
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import Field, model_validator

from autoscreen.models import AutoScreenModel
from autoscreen.normalize.text import fold_alefs, plain

NOT_SUPPLIED = "NOT_SUPPLIED"
EXEMPT = "english_exempt_countries.yaml"
GPA_SCALES = "gpa_scales.yaml"
EQUIVALENTS = "english_equivalents.yaml"
TAXONOMY = "field_taxonomy.yaml"
BRANCH_FIELDS = "branch_fields.yaml"
ENGLISH_RELATED = "english_related.yaml"
RANKINGS = "rankings"  # a folder with one file for each edition
WHY = {
    EXEMPT: "countries whose graduates need no English test (LP-ENG)",
    GPA_SCALES: "grades of other countries on a 4.0 scale (LP-GPA, IR-GPA-L)",
    EQUIVALENTS: "other English tests against IELTS (IR-ENG-L, IR-ENG-AP, IR-ENG-EN)",
    TAXONOMY: "field code of each major (IR-FIELD)",
    BRANCH_FIELDS: "field codes taught at the branch (IR-FIELD)",
    ENGLISH_RELATED: "specializations related to English (IR-ENG-EN)",
    f"{RANKINGS}/": "QS, THE and Shanghai editions by year (IR-RANK-L, IR-RANK-AP)",
}


# Reading 11 editions takes seconds without the C loader.
_LOADER: Any = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def key(text: str) -> str:
    return fold_alefs(plain(text))


def institution_key(text: str) -> str:
    """A name without accents, punctuation, bracketed text or a leading "the". Names must then be
    equal: a similar name is often another institution, or a campus abroad."""
    text = re.sub(r"\([^)]*\)", " ", key(text)).replace("&", " and ")
    text = unicodedata.normalize("NFKD", text.translate(str.maketrans("øłđı", "oldi")))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’‘ʻʼ`´]", "", text)
    return re.sub(r"^the ", "", " ".join(re.findall(r"[^\W_]+", text)))


class Approval(AutoScreenModel):
    """A conversion decides nothing until the committee has approved it. Until then a rule shows
    what it would give, and the result stays UNKNOWN."""

    status: Literal["PROPOSED", "APPROVED"]
    approved_by: str | None = None
    approved_on: date | None = None

    @model_validator(mode="after")
    def _signed(self) -> Self:
        if self.approved and not (self.approved_by and self.approved_on):
            raise ValueError("an APPROVED table needs approved_by and approved_on")
        return self

    @property
    def approved(self) -> bool:
        return self.status == "APPROVED"


class Point(AutoScreenModel):
    result: Decimal
    gpa_4: Decimal = Field(ge=0, le=4)


class GradeSystem(AutoScreenModel):
    """How one country's results convert. The same percentage means different things abroad."""

    id: str
    countries: tuple[str, ...] = Field(min_length=1)  # two-letter codes
    scale: str | None = None  # as printed: "%", "10", "5"; None for classes
    method: Literal["linear", "steps"] = "linear"  # between two points, or the lower point
    points: tuple[Point, ...] = ()
    classes: dict[str, Decimal] = Field(default_factory=dict)
    source: str = Field(min_length=1)
    note: str = ""

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if bool(self.classes) == bool(self.points) or bool(self.points) != bool(self.scale):
            raise ValueError(f"{self.id} needs a scale with points, or classes")
        pairs = [(p.result, p.gpa_4) for p in self.points]
        rising = all(a[0] < b[0] and a[1] <= b[1] for a, b in zip(pairs, pairs[1:], strict=False))
        if not rising:
            raise ValueError(f"{self.id}: the points must rise")
        return self

    def convert(self, result: Decimal) -> Decimal | None:
        """None outside the points: nothing is extended beyond the published table."""
        below = [p for p in self.points if p.result <= result]
        above = [p for p in self.points if p.result >= result]
        if not below or (not above and self.method == "linear"):
            return None
        low = below[-1]
        if self.method == "steps" or low.result == result:
            return low.gpa_4
        high = above[0]
        share = (result - low.result) / (high.result - low.result)
        return low.gpa_4 + share * (high.gpa_4 - low.gpa_4)


class GradeSystems(Approval):
    systems: tuple[GradeSystem, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _no_overlap(self) -> Self:
        seen = [(c, s.scale) for s in self.systems for c in s.countries]
        if len(set(seen)) < len(seen):
            raise ValueError(f"{GPA_SCALES}: two systems cover one country and scale")
        return self

    def find(self, country: str, scale: str | None) -> GradeSystem | None:
        same = {"100": "%"}.get(scale or "", scale)
        return next((s for s in self.systems if country in s.countries and s.scale == same), None)


class Equivalent(AutoScreenModel):
    """Scores of one test that equal an IELTS band, for tests taken in a period."""

    id: str
    test: str  # the name used in the facts: TOEFL, PTE or CAMBRIDGE
    lowest: Decimal  # a score outside these limits is on another scale
    highest: Decimal
    taken_from: date | None = None
    taken_before: date | None = None
    scores: dict[str, Decimal] = Field(min_length=1)  # IELTS band -> lowest equal score
    source: str = Field(min_length=1)
    note: str = ""


class Equivalents(Approval):
    names: dict[str, tuple[str, ...]] = Field(default_factory=dict)  # read by reference.py
    equivalents: tuple[Equivalent, ...] = Field(min_length=1)

    def find(self, test: str, taken: date) -> Equivalent | None:
        found = [
            e
            for e in self.equivalents
            if e.test == test
            and (e.taken_from is None or taken >= e.taken_from)
            and (e.taken_before is None or taken < e.taken_before)
        ]
        return found[0] if len(found) == 1 else None


class RankedInstitution(AutoScreenModel):
    names: tuple[str, ...] = Field(min_length=1)
    country: str | None = None  # two-letter code; None when countries.yaml does not hold it
    rank: str = Field(pattern=r"^\d+(-\d+)?$")  # "120", or a band such as "801-1000"

    @property
    def span(self) -> tuple[int, int]:
        best, _, worst = self.rank.partition("-")
        return int(best), int(worst or best)


class Edition(AutoScreenModel):
    ranking: str
    year: int
    released: date | None = None  # QS 2020 came out in June 2019
    size: int = Field(ge=1)  # how many institutions the edition ranks
    source: str = ""
    institutions: tuple[RankedInstitution, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ranks_fit(self) -> Edition:
        for i in self.institutions:
            best, worst = i.span
            if not 1 <= best <= worst <= self.size:
                raise ValueError(f"{self.ranking} {self.year}: rank {i.rank} is not possible")
        return self

    @cached_property
    def _by_name(self) -> dict[str, list[RankedInstitution]]:
        out: dict[str, list[RankedInstitution]] = {}
        for i in self.institutions:
            for name in {institution_key(n) for n in i.names}:
                out.setdefault(name, []).append(i)
        return out

    def named(self, name: str) -> list[RankedInstitution]:
        """Every institution listed under this name, in any country."""
        return self._by_name.get(institution_key(name), [])


class EnglishRelated(AutoScreenModel):
    specializations: tuple[str, ...] = ()
    job_codes: tuple[str, ...] = ()

    def holds(self, specialization: str | None, job_code: str | None) -> bool:
        return (key(specialization or "") in {key(s) for s in self.specializations}) or (
            key(job_code or "") in {key(c) for c in self.job_codes}
        )


class RuleTables(AutoScreenModel):
    exempt_countries: frozenset[str] | None = None  # two-letter codes
    grades: GradeSystems | None = None
    equivalents: Equivalents | None = None
    fields: dict[str, str] | None = None  # major in plain form -> field code
    branch_fields: frozenset[str] | None = None
    english_related: EnglishRelated | None = None
    editions: tuple[Edition, ...] = ()

    def field_of(self, major: str) -> str | None:
        """A certificate may print "in Chemistry"; the reader copies the "in" with it."""
        return (self.fields or {}).get(re.sub(r"^in ", "", key(major)))


def _read(folder: Path, name: str) -> Any:
    path = folder / name
    data = yaml.load(path.read_text(encoding="utf-8"), _LOADER) if path.is_file() else None
    return None if data is None or data.get("status") == NOT_SUPPLIED else data


def _fields(data: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for code, majors in data["fields"].items():
        for major in majors:
            if out.setdefault(key(major), code) != code:
                raise ValueError(f"{TAXONOMY}: '{major}' is under two field codes")
    return out


def load_tables(folder: Path) -> RuleTables:
    exempt, grades = _read(folder, EXEMPT), _read(folder, GPA_SCALES)
    equivalents = _read(folder, EQUIVALENTS)
    taxonomy, branch = _read(folder, TAXONOMY), _read(folder, BRANCH_FIELDS)
    english = _read(folder, ENGLISH_RELATED)
    related = None
    if english is not None:
        related = EnglishRelated(
            specializations=english.get("specializations") or (),
            job_codes=english.get("job_codes") or (),
        )
    editions = [
        Edition.model_validate(data)
        for path in sorted((folder / RANKINGS).glob("*.yaml"))
        if (data := _read(path.parent, path.name)) is not None
    ]
    if len({(e.ranking, e.year) for e in editions}) < len(editions):
        raise ValueError("two ranking files hold the same edition")
    return RuleTables(
        exempt_countries=frozenset(c["code"] for c in exempt["countries"]) if exempt else None,
        grades=GradeSystems.model_validate(grades) if grades else None,
        equivalents=Equivalents.model_validate(equivalents) if equivalents else None,
        fields=_fields(taxonomy) if taxonomy else None,
        branch_fields=frozenset(branch["fields"]) if branch else None,
        english_related=related,
        editions=tuple(editions),
    )


def missing_tables(tables: RuleTables) -> list[str]:
    """File names that the committee still has to supply."""
    have = {
        EXEMPT: tables.exempt_countries,
        GPA_SCALES: tables.grades,
        EQUIVALENTS: tables.equivalents,
        TAXONOMY: tables.fields,
        BRANCH_FIELDS: tables.branch_fields,
        ENGLISH_RELATED: tables.english_related,
        f"{RANKINGS}/": tables.editions or None,
    }
    return [name for name, table in have.items() if table is None]


def proposed_tables(tables: RuleTables) -> list[str]:
    """Conversion tables that still need the committee's approval."""
    have: dict[str, Approval | None] = {
        GPA_SCALES: tables.grades,
        EQUIVALENTS: tables.equivalents,
    }
    return [name for name, table in have.items() if table is not None and not table.approved]
