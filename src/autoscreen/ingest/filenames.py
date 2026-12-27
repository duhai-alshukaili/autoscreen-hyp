"""Parse portal file names: <application number>_<slot label><36-char UUID><original name>."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

_PATTERN = re.compile(
    r"^(?P<app>\d+)_(?P<slot>.*?)"
    r"(?P<uuid>[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
    r"(?P<orig>.+)$",
    re.DOTALL,
)


@dataclass(frozen=True)
class ParsedName:
    application_number: str | None
    slot_label: str | None
    upload_uuid: str | None
    original_name: str
    flags: tuple[str, ...] = ()


def parse_file_name(name: str, known_slots: Collection[str]) -> ParsedName:
    """Split a portal file name. Never fails: an unfit name is kept whole and flagged.

    The slot label is whatever sits between the application number and the first UUID. A label
    not in ``known_slots`` is kept but flagged ``unknown_slot_label``.
    """
    m = _PATTERN.match(name)
    if m is None:
        return ParsedName(None, None, None, name, ("filename_unparsed",))
    slot = m["slot"] or None
    flags = ("unknown_slot_label",) if slot is not None and slot not in known_slots else ()
    return ParsedName(m["app"], slot, m["uuid"], m["orig"], flags)
