"""Score the checked values of a run at each confidence level (docs/specs/06-evaluation.md).

The figure that decides acceptance is the number of wrong values at HIGH.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from autoscreen.evaluate.score import DECIDING, INVENTED, MISREAD, Outcome, compare
from autoscreen.evaluate.truth import PageKey, Truth, TruthProblem, page_key
from autoscreen.models import Confidence, DegreeLevel
from autoscreen.read.table import DEGREE_FIELDS
from autoscreen.report.run_folder import FIELD_COLUMNS, FIELDS_CSV

DETAILS = "scored.csv"
KINDS = (Outcome.RIGHT.value, Outcome.PARTIAL.value, INVENTED, MISREAD)  # best to worst
_BAD = (INVENTED, MISREAD)
_ORDER = [c.value for c in Confidence]
_LEVELS = ["", *(level.value for level in DegreeLevel)]
Row = Mapping[str, str]


@dataclass(frozen=True)
class RunCell:
    """One field of one page. Holds applicant data."""

    file: str
    page: int
    field: str
    arabic: bool
    confidence: str  # empty when no reading gave a value
    kind: str  # one of KINDS, or missed, or unread
    fact: bool  # the applicant's facts rest on it
    printed: str
    correct: str
    failed_checks: tuple[str, ...]
    flags: str


def load_fields(folder: Path) -> list[dict[str, str]]:
    path = folder / FIELDS_CSV
    if not path.is_file():
        raise ValueError(f"the run folder has no {FIELDS_CSV}")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != FIELD_COLUMNS:
            raise ValueError(f"{FIELDS_CSV} does not have the expected columns")
        return list(reader)


def score_run(rows: Sequence[Row], truth: Truth) -> tuple[RunCell, ...]:
    """Pages without reference values are left out."""
    pages: dict[PageKey, list[Row]] = {}
    paths: dict[PageKey, str] = {}
    for row in rows:
        key = page_key(row["file"], int(row["page"]))
        if paths.setdefault(key, row["file"]) != row["file"] and key in truth:
            raise TruthProblem("two different files in the run have the same name")
        pages.setdefault(key, []).append(row)
    cells = []
    for key in sorted(pages.keys() & truth.keys()):
        own = pages[key]
        # The reference values record the highest degree on each page.
        top = max((_LEVELS.index(r["degree_level"]) for r in own), default=0)
        arabic = any(r["route"] == "arabic" for r in own)
        unread = any("_failed" in r["flags"] for r in own if r["field"] == "doc_type")
        for name, wanted in sorted(truth[key].items()):
            found = [
                r
                for r in own
                if r["field"] == name
                and (name not in DEGREE_FIELDS or r["degree_level"] == _LEVELS[top])
                and (r["first"] or r["second"])
            ]
            correct = " | ".join(wanted.accepted)
            if not found:
                if wanted.accepted and not wanted.optional:
                    kind = Outcome.UNREAD.value if unread else Outcome.MISSED.value
                    cells.append(RunCell(*key, name, arabic, "", kind, False, "", correct, (), ""))
                continue
            row = min(found, key=lambda r: _ORDER.index(r["confidence"]))
            # Without one value to judge, the better reading counts: was a right value held back?
            printed = [row["printed"]] if row["printed"] else [row["first"], row["second"]]
            kinds = [_kind(name, p, wanted.accepted) for p in printed if p]
            cells.append(
                RunCell(
                    *(*key, name, arabic, row["confidence"], min(kinds, key=KINDS.index)),
                    row["fact"] == "y",
                    " | ".join(p for p in printed if p),
                    correct,
                    tuple(row["failed_checks"].split()),
                    row["flags"],
                )
            )
    return tuple(cells)


def _kind(field: str, printed: str, accepted: Sequence[str]) -> str:
    outcome = compare(field, printed, accepted)
    if outcome is not Outcome.WRONG:
        return outcome.value
    return MISREAD if accepted else INVENTED


def run_summary(cells: Sequence[RunCell]) -> str:
    """Counts only: safe to show and to send on."""
    deciding = [c for c in cells if c.field in DECIDING]
    wrong = [c for c in deciding if c.confidence == "HIGH" and c.kind in _BAD]
    facts = [c for c in wrong if c.fact]
    arabic = sum(c.arabic for c in wrong)
    pages = len({(c.file, c.page) for c in cells})
    lines = [
        f"{pages} page(s) scored.",
        "",
        f"WRONG AT HIGH CONFIDENCE: {len(wrong)}  ({arabic} on Arabic pages). "
        f"{len(facts)} of them became a fact about the applicant.",
        "The tool may be used for a real round only when this is 0.",
    ]
    for title, part in (
        ("Deciding fields, all pages", deciding),
        ("Deciding fields, Arabic pages", [c for c in deciding if c.arabic]),
        ("Page type, names and other fields", [c for c in cells if c.field not in DECIDING]),
    ):
        if part:
            lines += ["", _line(title, KINDS)]
            for level in _ORDER:
                lines.append(_counts(f"  {level}", [c for c in part if c.confidence == level]))
            gone = Counter(c.kind for c in part if not c.confidence)
            lines.append(f"  not found: {gone['missed']} missed, {gone['unread']} unread")
    lines += [
        "",
        "CONFLICT, and values that a check rejected, count as right when one of the readings is.",
        "",
        _line("Failed check, on a value that is", ("right", "wrong")),
    ]
    for check in sorted({f for c in deciding for f in c.failed_checks}):
        hit = [c for c in deciding if check in c.failed_checks]
        bad = sum(c.kind in _BAD for c in hit)
        lines.append(f"  {check:<34}{len(hit) - bad:>9}{bad:>9}")
    lines += ["", _line("HIGH, each deciding field", KINDS)]
    for field in DECIDING:
        mine = [c for c in deciding if c.field == field and c.confidence == "HIGH"]
        if mine:
            lines.append(_counts(f"  {field}", mine))
    return "\n".join(lines)


def _line(title: str, columns: Iterable[str]) -> str:
    return f"{title:<36}" + "".join(f"{c:>9}" for c in columns)


def _counts(title: str, cells: Iterable[RunCell]) -> str:
    found = Counter(c.kind for c in cells)
    return f"{title:<36}" + "".join(f"{found[k]:>9}" for k in KINDS)


def write_run_cells(path: Path, cells: Iterable[RunCell]) -> None:
    """Applicant data. Replaces the file, which can always be made again."""
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ("outcome", "confidence", "fact", "file", "page", "arabic", "field", "read")
            + ("correct", "failed_checks", "flags")
        )
        for c in cells:
            writer.writerow(
                (c.kind, c.confidence, "y" if c.fact else "", c.file, c.page)
                + ("y" if c.arabic else "", c.field, c.printed, c.correct)
                + (" ".join(c.failed_checks), c.flags)
            )
