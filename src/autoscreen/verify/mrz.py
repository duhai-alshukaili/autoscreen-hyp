"""The machine-readable zone on the back of an ID card (three lines of 30 characters, TD1).

Check digits: ICAO Doc 9303, part 3, section 4.9 (weights 7, 3, 1; A is 10 to Z is 35; ``<`` is 0).
https://www.icao.int/publications/doc-series/doc-9303
Positions of the fields and of the overall check digit: Doc 9303, part 5, section 4.2, taken from
published descriptions of it, not from the document itself.

Nothing is ever corrected or added: a letter O read for a zero makes the zone invalid.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

LINE = 30
_FIRST = re.compile(r"[ACI][A-Z<][A-Z<]{3}[A-Z0-9<]{9}[0-9<]")
_SECOND = re.compile(r"[A-Z0-9]{6}[A-Z0-9][MFX<][A-Z0-9]{6}[A-Z0-9][A-Z<]{3}")


@dataclass(frozen=True)
class Zone:
    valid: bool
    document_number: str
    date_of_birth: str | None  # ISO
    nationality: str  # three letters


def _value(char: str) -> int:
    if char == "<":
        return 0
    return int(char) if char.isdigit() else ord(char) - ord("A") + 10


def check_digit(text: str) -> int:
    return sum(_value(c) * (7, 3, 1)[i % 3] for i, c in enumerate(text)) % 10


def _birth_date(text: str, this_year: int) -> str | None:
    """Two-digit year: the latest century that is not in the future."""
    if not text.isdigit():
        return None
    year = 2000 + int(text[:2])
    if year > this_year:
        year -= 100
    try:
        return date(year, int(text[2:4]), int(text[4:6])).isoformat()
    except ValueError:
        return None


def read_zone(lines: Sequence[str], this_year: int) -> Zone | None:
    """None when the lines hold no zone at all, such as a word a reader put there."""
    clean = ["".join(line.upper().split()) for line in lines]
    first = next((x for x in clean if _FIRST.match(x) and len(x) <= LINE), None)
    second = next((x for x in clean if _SECOND.match(x) and len(x) <= LINE), None)
    if first is None or second is None:
        return None
    parts = [
        (first[5:14], first[14]),
        (second[:6], second[6]),
        (second[8:14], second[14]),
    ]
    if len(first) == len(second) == LINE:
        parts.append((first[5:] + second[:7] + second[8:15] + second[18:29], second[29]))
    born = _birth_date(second[:6], this_year)
    good = all(digit.isdigit() and check_digit(text) == int(digit) for text, digit in parts)
    return Zone(
        valid=good and born is not None and second[8:14].isdigit(),
        document_number=first[5:14].strip("<"),
        date_of_birth=born,
        nationality=second[15:18].strip("<"),
    )
