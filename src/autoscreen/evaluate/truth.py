"""Load reference values. Spec: docs/specs/06-evaluation.md, "The truth file".

Messages give row numbers and field names, never values or file names.
"""

from __future__ import annotations

import csv
import io
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from autoscreen.read.table import READ_FAILED, SINGLE_FIELDS

# Flat names used in the trials -> names in the readings file.
TRIAL_FIELDS = {
    "award_or_graduation_date": "award_date",
    "cumulative_gpa": "gpa",
    "degree_classification": "classification",
    "english_test_name": "english_test.name",
    "english_test_overall": "english_test.overall",
    "english_test_date": "english_test.test_date",
}
FIELDS = {**{f: f for f in SINGLE_FIELDS}, **TRIAL_FIELDS}
TRIAL_PAGE_TYPES = {
    "IELTS": "IELTS_TRF",
    "TOEFL": "TOEFL_REPORT",
    "OTHER_CERTIFICATE": "OTHER_CERT",
}
NOT_FIELDS = {"ERROR", READ_FAILED}  # rows about a page that a model could not read
MARK_COLUMNS = ("correct (y/n)", "mark")
REQUIRED = ("file", "page", "field", "correct_value")


class TruthProblem(ValueError):
    """The reference values cannot be used."""


@dataclass(frozen=True)
class TruthValue:
    accepted: tuple[str, ...]  # any of these is right; empty when the page does not print it
    optional: bool  # leaving it out is not an omission


PageKey = tuple[str, int]
Truth = dict[PageKey, dict[str, TruthValue]]


def page_key(file: str, page: int) -> PageKey:
    """Base name and page. Paths may use either slash."""
    return unicodedata.normalize("NFC", file.replace("\\", "/").rsplit("/", 1)[-1]), page


def _rows(path: Path) -> list[dict[str, str]]:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1256")  # Excel's older Arabic CSV format
    header = text.splitlines()[0] if text.strip() else ""
    reader = csv.DictReader(
        io.StringIO(text, newline=""), delimiter=max(",;\t", key=header.count), restval=""
    )
    missing = [c for c in REQUIRED if c not in (reader.fieldnames or ())]
    if missing:
        raise TruthProblem(f"{path.name} has no column {', '.join(missing)}")
    return [{k: (v or "").strip() for k, v in r.items() if isinstance(k, str)} for r in reader]


def load_truth(paths: Sequence[Path]) -> Truth:
    truth: Truth = {}
    seen: dict[tuple[PageKey, str], tuple[str, str]] = {}  # -> correct value, place
    for path in paths:
        # Row numbers as a spreadsheet shows them, if no cell holds a line break.
        for number, row in enumerate(_rows(path), start=2):
            name = row["field"]
            if name in NOT_FIELDS or not any(row.values()):
                continue
            field = FIELDS.get(name)
            if field is None:
                raise TruthProblem(f"{path.name}, row {number}: unknown field {name!r}")
            try:
                key = page_key(row["file"], int(float(row["page"])))
            except ValueError:
                raise TruthProblem(f"{path.name}, row {number}: page is not a number") from None
            correct = row["correct_value"]
            if field == "doc_type":
                correct = TRIAL_PAGE_TYPES.get(correct, correct)
            place = f"{number}" if len(paths) == 1 else f"{number} of {path.name}"
            earlier = seen.setdefault((key, field), (correct, place))
            if earlier[0] != correct:
                raise TruthProblem(
                    f"rows {earlier[1]} and {place} give different correct values for {field} "
                    "on the same page"
                )
            others = [row.get(c, "") for c in ("normalized_value", "also_correct")]
            accepted = tuple(dict.fromkeys(v for v in (correct, *others) if v)) if correct else ()
            mark = next((c for c in MARK_COLUMNS if c in row), None)
            optional = bool(
                correct and "value" in row and mark and not row["value"] and not row[mark]
            )
            page = truth.setdefault(key, {})
            old = page.get(field)
            if old is not None:
                accepted = tuple(dict.fromkeys((*old.accepted, *accepted)))
                optional = optional or old.optional
            page[field] = TruthValue(accepted, optional)
    return truth
