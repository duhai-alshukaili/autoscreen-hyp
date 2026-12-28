"""Compare a readings file with reference values. Spec: docs/specs/06-evaluation.md."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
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
NAMES = {"holder_name_en", "holder_name_ar"}
# Extra words may matter here: LP-ENG asks for IELTS for UKVI, not any IELTS.
PHRASES = {"degree_title", "major", "institution", "english_test.name", *NAMES}
CONTAINED_AGREES = {"degree_title", "major", "institution"}  # step 3.4 of the cross-check
TEST_NAMES = {
    "international english language testing system": "ielts",
    "test of english as a foreign language": "toefl",
}

_ALEFS = str.maketrans("أإآٱ", "اااا")
# Gregorian months as printed in the Gulf, in the Levant and in English, alefs already folded.
_MONTHS = (
    ("jan", "january", "يناير", "كانون الثاني"),
    ("feb", "february", "فبراير", "شباط"),
    ("mar", "march", "مارس", "اذار"),
    ("apr", "april", "ابريل", "نيسان"),
    ("may", "مايو", "ايار"),
    ("jun", "june", "يونيو", "يونيه", "حزيران"),
    ("jul", "july", "يوليو", "يوليه", "تموز"),
    ("aug", "august", "اغسطس", "اب"),
    ("sep", "sept", "september", "سبتمبر", "ايلول"),
    ("oct", "october", "اكتوبر", "تشرين الاول"),
    ("nov", "november", "نوفمبر", "تشرين الثاني"),
    ("dec", "december", "ديسمبر", "كانون الاول"),
)
_MONTH_NUMBER = {name: n for n, names in enumerate(_MONTHS, start=1) for name in names}
_MONTH = rf"(?P<name>{'|'.join(sorted(_MONTH_NUMBER, key=len, reverse=True))})\.?"
_DAY = r"(?<!\d)(?P<d>\d{1,2})"
_YEAR = r"(?P<y>(?:19|20)\d\d)(?!\d)"  # Hijri years are far below 1900
_SEP = r"\s*[-/.]\s*"
_GAP = r"[\s,،/-]*"
_GREGORIAN = tuple(
    re.compile(pattern)
    for pattern in (
        rf"(?<!\d){_YEAR}{_SEP}(?P<m>\d{{1,2}}){_SEP}(?P<d>\d{{1,2}})(?!\d)",
        rf"{_DAY}{_SEP}(?P<m>\d{{1,2}}){_SEP}{_YEAR}",
        rf"{_DAY}(?:st|nd|rd|th)?{_GAP}(?:of\s+)?{_MONTH}{_GAP}{_YEAR}",
        rf"(?<!\w){_MONTH}\s*(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[\s,،]+{_YEAR}",
    )
)
_NUMBER = re.compile(r"(\d+(?:[.,\u066b]\d+)?)%?")
_OUT_OF = re.compile(r"\s*(?:/|\bout\s+of\b|\bمن\b)\s*")
_ARABIC_MARKS = re.compile("[\u0610-\u061a\u0640\u064b-\u065f\u0670]")  # diacritics and tatweel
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


def _plain(text: str) -> str:
    text = normalize_page_text(unicodedata.normalize("NFKC", text))
    return _ARABIC_MARKS.sub("", text).casefold()


def _gregorian(text: str) -> set[date]:
    """Every complete Gregorian date in the text, whatever words surround it."""
    found = set()
    for match in (m for pattern in _GREGORIAN for m in pattern.finditer(text)):
        part = match.groupdict()
        month = _MONTH_NUMBER[part["name"]] if "name" in part else int(part["m"])
        try:
            found.add(date(int(part["y"]), month, int(part["d"])))
        except ValueError:
            continue  # no such day
    return found


def _date(text: str) -> str | None:
    """ISO form of a complete day-first date. None when the day or month is not printed, or when
    the text holds two different Gregorian dates."""
    text = text.translate(_ALEFS)
    found = _gregorian(text)
    if not found:
        try:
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


def _gpa(text: str) -> tuple[Decimal | None, Decimal | None]:
    """A GPA and, when printed beside it, its scale: ``3.10 out of 4.00``."""
    value, *scale = _OUT_OF.split(text, maxsplit=1)
    return _number(value), _number(scale[0]) if scale else None


def _same_gpa(a: str, b: str) -> bool:
    (value, scale), (other, other_scale) = _gpa(a), _gpa(b)
    return (
        value is not None
        and value == other
        and (scale is None or other_scale is None or scale == other_scale)
    )


def _same(field: str, a: str, b: str) -> bool:
    if "".join(a.split()) == "".join(b.split()):
        return True
    if field in DATES:
        day = _date(a)
        return day is not None and day == _date(b)
    if field == "gpa":
        return _same_gpa(a, b)
    if field == "gpa_scale":
        a, b = (_OUT_OF.sub("", t, count=1) if _OUT_OF.match(t) else t for t in (a, b))
    if field in NUMBERS:
        number = _number(a)
        return number is not None and number == _number(b)
    return False


def _holds(a: str, b: str) -> bool:
    """Whether all words of one phrase occur, in order and together, in the other."""
    short, long = sorted((re.findall(r"\w+", a), re.findall(r"\w+", b)), key=len)
    size = len(short)
    return size > 0 and any(long[i : i + size] == short for i in range(len(long) - size + 1))


def _comparable(field: str, text: str) -> str:
    text = _plain(text)
    if field in NAMES:
        return text.translate(_ALEFS)
    if field == "english_test.name":
        text = " ".join(text.split())
        for full, short in TEST_NAMES.items():
            text = text.replace(full, short)
    return text


def compare(field: str, raw: str, accepted: Iterable[str]) -> Outcome:
    read, wanted = _comparable(field, raw), [_comparable(field, a) for a in accepted]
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
