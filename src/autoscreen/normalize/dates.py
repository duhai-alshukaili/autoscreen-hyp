"""Gregorian dates in plain text (see ``normalize.text.plain``). Hijri dates are not converted."""

from __future__ import annotations

import re
from datetime import date, datetime

from dateutil import parser as dates

from autoscreen.normalize.text import fold_alefs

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
_YEAR_ONLY = re.compile(r"\W*((?:19|20)\d\d)\W*")


def gregorian_dates(text: str) -> set[date]:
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


def complete_date(text: str) -> str | None:
    """ISO form of a complete day-first date. None when the day or month is not printed, or when
    the text holds two different Gregorian dates."""
    text = fold_alefs(text)
    found = gregorian_dates(text)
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


def year_only(text: str) -> str | None:
    """The year, when nothing else is printed."""
    match = _YEAR_ONLY.fullmatch(text)
    return match[1] if match else None
