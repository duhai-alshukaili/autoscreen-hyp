"""Print counts, and write values and places to a separate file."""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from autoscreen.evaluate.score import (
    AGREED_KINDS,
    DECIDING,
    INVENTED,
    MISREAD,
    Agreement,
    Cell,
    Outcome,
    Score,
    agreements,
)

ROLES = ("first", "image_reading_1", "second")
_HEADER = "".join(f"{o.value:>9}" for o in Outcome) + f"{INVENTED:>11}{MISREAD:>9}"
_AGREED_HEADER = "".join(f"{k:>9}" for k in AGREED_KINDS)


def _counts(cells: Iterable[Cell]) -> str:
    cells = list(cells)
    found = Counter(c.outcome for c in cells)
    kinds = Counter(c.kind for c in cells)
    return "".join(f"{found[o]:>9}" for o in Outcome) + f"{kinds[INVENTED]:>11}{kinds[MISREAD]:>9}"


def _agreed_counts(agreed: Iterable[Agreement]) -> str:
    found = Counter(a.kind for a in agreed)
    return "".join(f"{found[k]:>9}" for k in AGREED_KINDS)


def _agreed_lines(agreed: list[Agreement]) -> list[str]:
    deciding = [a for a in agreed if a.field in DECIDING]
    lines = ["", f"{'Both readings give the same value':<36}{_AGREED_HEADER}"]
    for title, part in (
        ("all pages", deciding),
        ("Arabic pages", [a for a in deciding if a.arabic]),
        ("other pages", [a for a in deciding if not a.arabic]),
    ):
        lines.append(f"  {title:<34}{_agreed_counts(part)}")
    lines.append("  Each deciding field:")
    for field in DECIDING:
        mine = [a for a in deciding if a.field == field]
        if mine:
            lines.append(f"    {field:<32}{_agreed_counts(mine)}")
    return lines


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
    lines += [
        "",
        "Invented and misread add up to wrong. Invented: the page does not print the field.",
        *_agreed_lines(list(agreements(result.cells))),
        "Deciding fields only, before any check. A wrong value here could reach HIGH confidence.",
        "",
        f"{'Each field':<36}{_HEADER}",
    ]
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
    agreed = {(a.file, a.page, a.field) for a in agreements(result.cells)}
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ("outcome", "file", "page", "role", "arabic", "field", "read", "correct")
            + ("wrong_kind", "both_agree")
        )
        for c in result.cells:
            arabic = "y" if c.arabic else ""
            wrong_kind = c.kind if c.outcome is Outcome.WRONG else ""
            same = c.role in ("first", "second") and (c.file, c.page, c.field) in agreed
            writer.writerow(
                (c.outcome.value, c.file, c.page, c.role, arabic, c.field, c.read, c.correct)
                + (wrong_kind, "y" if same else "")
            )
