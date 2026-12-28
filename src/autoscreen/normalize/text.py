"""One plain form of printed text, for comparing. Values keep their printed form elsewhere."""

from __future__ import annotations

import re
import unicodedata

from autoscreen.normalize.digits import normalize_page_text

_ARABIC_MARKS = re.compile("[\u0610-\u061a\u0640\u064b-\u065f\u0670]")  # diacritics and tatweel
_TEST_NAMES = {
    "pearson test of english": "pte",
    "international english language testing system": "ielts",
    "test of english as a foreign language": "toefl",
}
_UKVI = re.compile(r"\bukvi\b|uk visas and immigration")
_ALEFS = str.maketrans("أإآٱ", "اااا")


def plain(text: str) -> str:
    """ASCII digits, no diacritics or invisible marks, case folded, single spaces."""
    text = normalize_page_text(unicodedata.normalize("NFKC", text))
    return " ".join(_ARABIC_MARKS.sub("", text).casefold().split())


def fold_alefs(text: str) -> str:
    return text.translate(_ALEFS)


def squash(text: str) -> str:
    return "".join(text.split())


def scripts(text: str) -> frozenset[str]:
    """Which of Arabic and Latin letters the text holds. Digits belong to neither."""
    names = {unicodedata.name(c, "").split(" ", 1)[0] for c in text if c.isalpha()}
    return frozenset(names & {"ARABIC", "LATIN"})


def holds(a: str, b: str) -> bool:
    """Whether all words of one phrase occur, in order and together, in the other."""
    short, long = sorted((re.findall(r"\w+", a), re.findall(r"\w+", b)), key=len)
    size = len(short)
    return size > 0 and any(long[i : i + size] == short for i in range(len(long) - size + 1))


def names_ukvi(text: str) -> bool:
    return bool(_UKVI.search(plain(text)))


def english_test_name(text: str) -> str:
    """The plain name of an English test, with the full names of IELTS, TOEFL and PTE shortened."""
    text = plain(text)
    for full, short in _TEST_NAMES.items():
        text = text.replace(full, short)
    return text
