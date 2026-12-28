"""Compare a readings file with reference values. Spec: docs/specs/06-evaluation.md."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from autoscreen.evaluate.truth import PageKey, Truth, TruthProblem, page_key
from autoscreen.models import DegreeLevel
from autoscreen.normalize.dates import complete_date, year_only
from autoscreen.normalize.numbers import number, same_gpa, scale
from autoscreen.normalize.text import english_test_name, fold_alefs, holds, plain, squash
from autoscreen.read.table import DEGREE_FIELDS, READ_FAILED, Row

# The 13 fields the trials counted, because an eligibility rule depends on them.
DECIDING = (
    *("civil_id_number", "date_of_birth", "nationality", "degree_title", "major", "institution"),
    *("award_date", "gpa", "gpa_scale", "classification"),
    *("english_test.name", "english_test.overall", "english_test.test_date"),
)
DATES = {"date_of_birth", "award_date", "english_test.test_date", "equivalency.decision_date"}
NUMBERS = {
    *("gpa", "gpa_scale"),
    *(f"english_test.{s}" for s in ("overall", "listening", "reading", "writing", "speaking")),
}
NAMES = {"holder_name_en", "holder_name_ar"}
# Extra words may matter here: LP-ENG asks for IELTS for UKVI, not any IELTS.
PHRASES = {"degree_title", "major", "institution", "english_test.name", *NAMES}
CONTAINED_AGREES = {"degree_title", "major", "institution"}  # step 3.4 of the cross-check
_LEVELS = {"": 0, DegreeLevel.BACHELOR: 1, DegreeLevel.MASTER: 2, DegreeLevel.PHD: 3}


class Outcome(StrEnum):
    RIGHT = "right"
    PARTIAL = "partial"  # one phrase holds the other whole; a person must judge
    WRONG = "wrong"
    MISSED = "missed"
    UNREAD = "unread"  # printed, but the reading of the page failed


INVENTED, MISREAD = "invented", "misread"
AGREED_KINDS = (Outcome.RIGHT.value, Outcome.PARTIAL.value, INVENTED, MISREAD)  # best to worst


@dataclass(frozen=True)
class Cell:
    """One field of one page in one reading. Holds applicant data."""

    file: str
    page: int
    role: str
    arabic: bool  # the page took the Arabic route, whatever this role did
    field: str
    read: str
    correct: str  # empty when the page does not print the field
    outcome: Outcome

    @property
    def kind(self) -> str:
        """The outcome, with wrong split by whether the page prints the field at all."""
        if self.outcome is not Outcome.WRONG:
            return self.outcome.value
        return MISREAD if self.correct else INVENTED


@dataclass(frozen=True)
class Agreement:
    """A value that both blind readings gave for one field of one page."""

    file: str
    page: int
    field: str
    arabic: bool
    kind: str  # of the worse reading: right, partial, misread or invented


@dataclass(frozen=True)
class Score:
    cells: tuple[Cell, ...]
    failed_pages: dict[str, int]  # role -> pages with reference values
    pages: int
    arabic_pages: int
    truth_pages_not_read: int
    pages_without_truth: int


def _same(field: str, a: str, b: str) -> bool:
    if squash(a) == squash(b):
        return True
    if field in DATES:
        day = complete_date(a)
        if day is None:  # a year alone; a CV may print it in brackets
            return year_only(a) is not None and year_only(a) == year_only(b)
        return day == complete_date(b)
    if field == "gpa":
        return same_gpa(a, b)
    if field in NUMBERS:
        read = scale if field == "gpa_scale" else number
        return read(a) is not None and read(a) == read(b)
    return False


def _comparable(field: str, text: str) -> str:
    if field in NAMES:
        return fold_alefs(plain(text))
    return english_test_name(text) if field == "english_test.name" else plain(text)


def compare(field: str, raw: str, accepted: Iterable[str]) -> Outcome:
    read, wanted = _comparable(field, raw), [_comparable(field, a) for a in accepted]
    if any(_same(field, read, w) for w in wanted):
        return Outcome.RIGHT
    if field in PHRASES and any(holds(read, w) for w in wanted):
        return Outcome.PARTIAL
    return Outcome.WRONG


def _values(rows: Sequence[Row]) -> dict[str, str]:
    """Field -> value of one reading. Degree fields come from the highest degree, because that is
    what the reference values record. The first entry wins between equal levels."""
    levels = {r.degree_index: _LEVELS.get(r.raw, 0) for r in rows if r.field == "degree_level"}
    best = max(levels, key=lambda i: levels[i], default="")
    return {r.field: r.raw for r in rows if r.field not in DEGREE_FIELDS or r.degree_index == best}


def score(rows: Sequence[Row], truth: Truth) -> Score:
    pages: dict[PageKey, dict[str, list[Row]]] = {}
    paths: dict[PageKey, str] = {}
    for row in rows:
        key = page_key(row.file, row.page)
        if paths.setdefault(key, row.file) != row.file and key in truth:
            raise TruthProblem(
                "two different files in the readings have the same name, so the reference values "
                "cannot be matched"
            )
        pages.setdefault(key, {}).setdefault(row.role, []).append(row)

    shared = sorted(pages.keys() & truth.keys())
    cells: list[Cell] = []
    failed: Counter[str] = Counter()
    arabic_pages = 0
    for key in shared:
        arabic = any(r.route == "arabic" for part in pages[key].values() for r in part)
        arabic_pages += arabic
        for role, part in sorted(pages[key].items()):
            unread = any(r.field == READ_FAILED for r in part)
            failed[role] += unread
            values = _values(part)
            for field, wanted in sorted(truth[key].items()):
                read = values.get(field, "")
                if read:
                    outcome = compare(field, read, wanted.accepted)
                elif not wanted.accepted or wanted.optional:
                    continue
                else:
                    outcome = Outcome.UNREAD if unread else Outcome.MISSED
                correct = " | ".join(wanted.accepted)
                cells.append(Cell(*key, role, arabic, field, read, correct, outcome))
    return Score(
        cells=tuple(cells),
        failed_pages={role: n for role, n in sorted(failed.items()) if n},
        pages=len(shared),
        arabic_pages=arabic_pages,
        truth_pages_not_read=len(truth.keys() - pages.keys()),
        pages_without_truth=len(pages.keys() - truth.keys()),
    )


def agreements(cells: Iterable[Cell]) -> tuple[Agreement, ...]:
    """Where the first and second reading gave the same value, before any check of Stage 3.

    A wrong one could reach HIGH confidence. As in Stage 3, degree titles, majors and institutions
    also agree when one holds the other.
    """
    pairs: dict[tuple[str, int, str], dict[str, Cell]] = {}
    for cell in cells:
        if cell.read and cell.role in ("first", "second"):
            pairs.setdefault((cell.file, cell.page, cell.field), {})[cell.role] = cell
    found = []
    for (file, page, field), pair in sorted(pairs.items()):
        if len(pair) < 2:
            continue
        same = compare(field, pair["first"].read, [pair["second"].read])
        if same is Outcome.RIGHT or (same is Outcome.PARTIAL and field in CONTAINED_AGREES):
            kind = max((c.kind for c in pair.values()), key=AGREED_KINDS.index)
            found.append(Agreement(file, page, field, pair["first"].arabic, kind))
    return tuple(found)
