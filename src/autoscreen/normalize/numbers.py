"""Numbers and GPAs in plain text (see ``normalize.text.plain``)."""

from __future__ import annotations

import re
from decimal import Decimal

_NUMBER = re.compile(r"(\d+(?:[.,\u066b]\d+)?)%?")
OUT_OF = re.compile(r"\s*(?:/|\bout\s+of\b|\bمن\b)\s*")


# One result printed twice: "82% (3.28 / 4.00)", or the other way round.
_PERCENT = r"\d+(?:[.,\u066b]\d+)?\s*%"
_OF_FOUR = r"(\d(?:[.,\u066b]\d+)?)\s*(?:/|\bout\s+of\b|\bمن\b)\s*(4(?:[.,\u066b]0+)?)"
_GAP = r"[\s()\[\],;:=-]*"
_BOTH = (
    re.compile(f"{_PERCENT}{_GAP}{_OF_FOUR}{_GAP}"),
    re.compile(f"{_GAP}{_OF_FOUR}{_GAP}{_PERCENT}{_GAP}"),
)


def number(text: str) -> Decimal | None:
    """A number that is the whole text. A percent sign is allowed and dropped."""
    match = _NUMBER.fullmatch("".join(text.split()))
    return Decimal(re.sub("[,\u066b]", ".", match[1])) if match else None


def split_gpa(text: str) -> tuple[str, str | None]:
    """``3.10 out of 4.00`` as its two parts. A percentage beside them is left out: the printed
    result out of 4 is the one to use."""
    for both in _BOTH:
        if match := both.fullmatch(text):
            return match[1], match[2]
    value, *scale = OUT_OF.split(text, maxsplit=1)
    return value, scale[0] if scale else None


def gpa(text: str) -> tuple[Decimal | None, Decimal | None]:
    """A GPA and, when printed beside it, its scale."""
    value, scale = split_gpa(text)
    return number(value), number(scale) if scale else None


def same_gpa(a: str, b: str) -> bool:
    (value, scale), (other, other_scale) = gpa(a), gpa(b)
    return (
        value is not None
        and value == other
        and (scale is None or other_scale is None or scale == other_scale)
    )


def scale(text: str) -> Decimal | None:
    """The scale alone, also when printed as ``out of 4.00`` or ``/4``."""
    return number(OUT_OF.sub("", text, count=1) if OUT_OF.match(text) else text)
