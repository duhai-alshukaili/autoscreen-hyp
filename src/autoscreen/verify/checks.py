"""The checks on one printed value (docs/specs/03-cross-check.md, step 3.3).

Each takes one reading's value and returns whether it passed, or None when it does not apply.
What a failed check does is in ``REJECTS``; every other failed check gives LOW.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from autoscreen.models import DegreeReading, EnglishTestReading, PageValues, ReadValue
from autoscreen.normalize.dates import complete_date
from autoscreen.normalize.numbers import gpa, number, scale
from autoscreen.normalize.text import fold_alefs, plain, scripts, squash
from autoscreen.reference import Reference
from autoscreen.settings import ChecksSettings

CIVIL_ID = "CHK-CIVIL-ID"
GROUNDED = "CHK-GROUNDED"
LABEL = "CHK-LABEL"
GPA = "CHK-GPA"
GPA_LABEL = "CHK-GPA-LABEL"
CLASS = "CHK-CLASS"
SCRIPT = "CHK-SCRIPT"
RANGE = "CHK-RANGE"
IELTS_MEAN = "CHK-IELTS-MEAN"
MRZ_DIGITS = "CHK-MRZ-DIGITS"
MRZ_MATCH = "CHK-MRZ-MATCH"
CROSS_DOC = "CHK-CROSS-DOC"
REJECTS = frozenset({CIVIL_ID, GPA, CLASS, SCRIPT, RANGE})

DATES = frozenset(
    {"date_of_birth", "award_date", "english_test.test_date", "equivalency.decision_date"}
)
SKILLS = tuple(f"english_test.{s}" for s in ("listening", "reading", "writing", "speaking"))
BANDS = frozenset({*SKILLS, "english_test.overall"})

_FIELD_NAMES = frozenset(
    name
    for model in (PageValues, DegreeReading, EnglishTestReading)
    for key, info in model.model_fields.items()
    for name in (key, info.alias or key)
)
# Names with an underscore cannot be printed labels: the reader copied them from the schema.
_SCHEMA_NAMES = frozenset(name.casefold() for name in _FIELD_NAMES if "_" in name)


def printed_label(value: ReadValue) -> str | None:
    """The label in plain form, or None when it is missing or cannot be one."""
    label = fold_alefs(plain(value.label or ""))
    if label in _SCHEMA_NAMES or not any(c.isalpha() for c in label):
        return None
    return label


def label_fits(field: str, value: ReadValue, ref: Reference) -> bool | None:
    """False when the label names something else, such as a semester GPA or a student number."""
    label, words = printed_label(value), ref.label_words.get(field)
    if label is None or words is None:
        return None
    found = set(re.findall(r"\w+", label))
    return not any(w in label if "ARABIC" in scripts(w) else w in found for w in words)


def in_text(printed: str | None, text: str) -> bool:
    return printed is None or squash(plain(printed)) in squash(plain(text))


def grounded(value: ReadValue, text: str) -> bool:
    return in_text(value.raw, text)


def label_in_text(value: ReadValue, text: str) -> bool:
    """A field name in the exact spelling of the schema, such as "major", is no label either."""
    if printed_label(value) is None or value.label in _FIELD_NAMES:
        return True
    return in_text(value.label, text)


def gpa_is_number(raw: str, printed_scale: str | None) -> bool:
    """Numeric, and not above its scale when the same reading gives one."""
    value, beside = gpa(plain(raw))
    top = scale(plain(printed_scale)) if printed_scale else None
    tops = [t for t in (beside, top) if t is not None]
    return value is not None and all(value <= t for t in tops)


def is_class(raw: str, ref: Reference) -> bool:
    return plain(raw) in ref.degree_classes


def script_fits(field: str, raw: str) -> bool:
    return {"holder_name_ar": "ARABIC", "holder_name_en": "LATIN"}[field] in scripts(raw)


def age_on(born: date, day: date) -> int:
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def date_in_range(field: str, raw: str, today: date, cfg: ChecksSettings) -> bool | None:
    iso = complete_date(plain(raw))
    if iso is None:
        return None
    day = date.fromisoformat(iso)
    if field == "date_of_birth":
        return day <= today and cfg.min_age <= age_on(day, today) <= cfg.max_age
    return day <= today


def band_in_range(raw: str) -> bool:
    """An IELTS band: 0 to 9 in half steps."""
    band = number(plain(raw))
    return band is not None and 0 <= band <= 9 and band % Decimal("0.5") == 0


def ielts_overall(skills: Sequence[Decimal]) -> Decimal:
    """The mean of the four skills to the nearest half band; .25 and .75 go up.

    https://ielts.org/take-a-test/your-results/ielts-scoring-in-detail
    """
    halves = sum(skills, Decimal(0)) / len(skills) * 2
    return (halves + Decimal("0.5")) // 1 / 2


def ielts_mean_fits(test: EnglishTestReading) -> bool | None:
    """None when the reading lacks one of the five bands."""
    values = (test.listening, test.reading, test.writing, test.speaking, test.overall)
    bands = [number(plain(v.raw)) if v.raw else None for v in values]
    known = [b for b in bands if b is not None]
    if len(known) < len(bands):
        return None
    return ielts_overall(known[:4]) == known[4]
