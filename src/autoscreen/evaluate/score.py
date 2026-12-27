"""Compare a readings file with reference values. Spec: docs/specs/06-evaluation.md."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from dateutil import parser as dates

from autoscreen.evaluate.truth import PageKey, Truth, TruthProblem, page_key
from autoscreen.models import DegreeLevel
from autoscreen.normalize.digits import normalize_page_text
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
PHRASES = {"degree_title", "major", "institution"}

_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_NUMBER = re.compile(r"(\d+(?:[.,\u066b]\d+)?)%?")
_ARABIC_MARKS = re.compile("[\u0610-\u061a\u0640\u064b-\u065f\u0670]")  # diacritics and tatweel
_LEVELS = {"": 0, DegreeLevel.BACHELOR: 1, DegreeLevel.MASTER: 2, DegreeLevel.PHD: 3}


class Outcome(StrEnum):
    RIGHT = "right"
    PARTIAL = "partial"  # one phrase holds the other whole; a person must judge
    WRONG = "wrong"
    MISSED = "missed"
    UNREAD = "unread"  # printed, but the reading of the page failed


@dataclass(frozen=True)
class Cell:
    """One field of one page in one reading. Holds applicant data."""

    file: str
    page: int
    role: str
    arabic: bool  # the page took the Arabic route, whatever this role did
    field: str
    read: str
    correct: str
    outcome: Outcome


@dataclass(frozen=True)
class Score:
    cells: tuple[Cell, ...]
    failed_pages: dict[str, int]  # role -> pages with reference values
    pages: int
    arabic_pages: int
    truth_pages_not_read: int
    pages_without_truth: int


def _plain(text: str) -> str:
    text = normalize_page_text(unicodedata.normalize("NFKC", text))
    return _ARABIC_MARKS.sub("", text).casefold()


def _date(text: str) -> str | None:
    """ISO form of a complete day-first date. None when the day or month is not printed."""
    iso = _ISO.fullmatch(text.strip())
    try:
        if iso:
            return datetime(*map(int, iso.groups())).date().isoformat()  # type: ignore[arg-type]
        # Whatever is missing comes from the default, so two defaults must give one answer.
        found = {
            dates.parse(text, dayfirst=True, default=datetime(year, month, day)).date()
            for year, month, day in ((2000, 1, 1), (2001, 2, 2))
        }
    except (ValueError, OverflowError):
        return None
    return found.pop().isoformat() if len(found) == 1 else None


def _number(text: str) -> Decimal | None:
    match = _NUMBER.fullmatch("".join(text.split()))
    return Decimal(re.sub("[,\u066b]", ".", match[1])) if match else None


def _same(field: str, a: str, b: str) -> bool:
    if "".join(a.split()) == "".join(b.split()):
        return True
    if field in DATES:
        day = _date(a)
        return day is not None and day == _date(b)
    if field in NUMBERS:
        number = _number(a)
        return number is not None and number == _number(b)
    return False


def _holds(a: str, b: str) -> bool:
    """Whether all words of one phrase occur, in order and together, in the other."""
    short, long = sorted((re.findall(r"\w+", a), re.findall(r"\w+", b)), key=len)
    size = len(short)
    return size > 0 and any(long[i : i + size] == short for i in range(len(long) - size + 1))


def compare(field: str, raw: str, accepted: Iterable[str]) -> Outcome:
    read, wanted = _plain(raw), [_plain(a) for a in accepted]
    if any(_same(field, read, w) for w in wanted):
        return Outcome.RIGHT
    if field in PHRASES and any(_holds(read, w) for w in wanted):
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
