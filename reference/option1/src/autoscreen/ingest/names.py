"""Applicant folder-name normalization."""

from __future__ import annotations

import re
import unicodedata

_SPACES = re.compile(r"\s+")


def normalize_folder_name(name: str) -> str:
    """Unicode NFKC, collapse runs of whitespace to one space, trim."""
    return _SPACES.sub(" ", unicodedata.normalize("NFKC", name)).strip()


def name_key(name: str) -> str:
    """Comparison key for fuzzy matching: normalized and case-folded."""
    return normalize_folder_name(name).casefold()
