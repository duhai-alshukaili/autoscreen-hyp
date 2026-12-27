"""Answers in the readers' schema, for the fake server."""

from typing import Any

DEGREE_FIELDS = (
    "degree_title",
    "major",
    "institution",
    "institution_country",
    "award_date",
    "gpa",
    "gpa_scale",
    "classification",
)


def value(raw: str | None = None, label: str | None = None) -> dict[str, str | None]:
    return {"raw": raw, "label": label}


def degree(level: str | None = "BACHELOR", **raw: str) -> dict[str, Any]:
    return {"degree_level": level, **{f: value(raw.get(f)) for f in DEGREE_FIELDS}}


def page_values(**changes: Any) -> dict[str, Any]:
    empty: dict[str, Any] = {
        "doc_type": "DEGREE_CERTIFICATE",
        "holder_name_en": value(),
        "holder_name_ar": value(),
        "civil_id_number": value(),
        "other_id_numbers": [],
        "date_of_birth": value(),
        "nationality": value(),
        "mrz_lines": [],
        "degrees": [],
        "english_test": None,
        "equivalency": None,
        "employment": None,
    }
    return {**empty, **changes}
