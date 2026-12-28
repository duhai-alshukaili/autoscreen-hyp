"""Numbers and GPAs in plain text (see ``normalize.text.plain``)."""

from __future__ import annotations

import re
from decimal import Decimal

_NUMBER = re.compile(r"(\d+(?:[.,\u066b]\d+)?)%?")
OUT_OF = re.compile(r"\s*(?:/|\bout\s+of\b|\bمن\b)\s*")


def number(text: str) -> Decimal | None:
    """A number that is the whole text. A percent sign is allowed and dropped."""
    match = _NUMBER.fullmatch("".join(text.split()))
    return Decimal(re.sub("[,\u066b]", ".", match[1])) if match else None


def split_gpa(text: str) -> tuple[str, str | None]:
    """``3.10 out of 4.00`` as its two parts."""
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
