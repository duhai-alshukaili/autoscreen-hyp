"""Print counts, and write values and places to a separate file."""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from autoscreen.evaluate.score import DECIDING, Cell, Outcome, Score

ROLES = ("first", "image_reading_1", "second")
_HEADER = "".join(f"{o.value:>9}" for o in Outcome)


def _counts(cells: Iterable[Cell]) -> str:
    found = Counter(c.outcome for c in cells)
    return "".join(f"{found[o]:>9}" for o in Outcome)


def summary(result: Score) -> str:
    """Counts only: safe to show and to send on."""
    lines = [
        f"{result.pages} page(s) scored, {result.arabic_pages} of them on the Arabic route.",
        f"{result.truth_pages_not_read} page(s) with reference values are not in the readings; "
        f"{result.pages_without_truth} page(s) read have no reference values.",
    ]
    lines += [f"{n} page(s) failed in the {role} reading." for role, n in _failed(result)]
    deciding = [c for c in result.cells if c.field in DECIDING]
    groups = {
        "Deciding fields, all pages": deciding,
        "Deciding fields, Arabic pages": [c for c in deciding if c.arabic],
        "Deciding fields, other pages": [c for c in deciding if not c.arabic],
        "Page type, names and other fields": [c for c in result.cells if c.field not in DECIDING],
    }
    for title, cells in groups.items():
        if cells:
            lines += ["", f"{title:<36}{_HEADER}"]
            for role in ROLES:
                mine = [c for c in cells if c.role == role]
                if mine:
                    lines.append(f"  {role:<34}{_counts(mine)}")
    lines += ["", f"{'Each field':<36}{_HEADER}"]
    for field in sorted({c.field for c in result.cells}, key=_field_order):
        for role in ("first", "second"):
            mine = [c for c in result.cells if (c.field, c.role) == (field, role)]
            if mine:
                lines.append(f"  {field:<24}{role:<10}{_counts(mine)}")
    return "\n".join(lines)


def _failed(result: Score) -> list[tuple[str, int]]:
    return [(r, result.failed_pages[r]) for r in ROLES if r in result.failed_pages]


def _field_order(field: str) -> tuple[int, str]:
    return (DECIDING.index(field) if field in DECIDING else len(DECIDING), field)


def write_cells(path: Path, result: Score) -> None:
    """Applicant data. Replaces the file, which can always be made again."""
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(("outcome", "file", "page", "role", "arabic", "field", "read", "correct"))
        for c in result.cells:
            arabic = "y" if c.arabic else ""
            writer.writerow(
                (c.outcome.value, c.file, c.page, c.role, arabic, c.field, c.read, c.correct)
            )
