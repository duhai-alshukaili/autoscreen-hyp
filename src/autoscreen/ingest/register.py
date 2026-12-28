"""Read the applicant register and link applicant folders to its rows."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException
from rapidfuzz import fuzz

from autoscreen.ingest.names import name_key
from autoscreen.models import JobType, RegisterRow, Route

log = logging.getLogger(__name__)

COLUMNS = {
    "Sno": "sno",
    "Candidate Name": "candidate_name",
    "ID": "register_id",
    "Country": "country",
    "English": "english_self_reported",
    "JobCode": "job_code",
    "Specialization": "specialization",
    "JobType": "job_type",
    "Program Code": "program_code",
}


class RegisterError(ValueError):
    """The register workbook cannot be used (missing columns, bad Sno)."""


def _text(value: object) -> str | None:
    """Cell value as text; numbers lose a trailing .0; empty becomes None."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text or None


def read_register(path: Path) -> tuple[RegisterRow, ...]:
    """Read ``applicants.xlsx`` (first sheet, header in row 1) into rows sorted by Sno."""
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except (InvalidFileException, BadZipFile, KeyError, OSError) as error:
        raise RegisterError("the register cannot be opened as an .xlsx workbook") from error
    try:
        ws = wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        header = [_text(h) for h in next(rows, ())]
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            raise RegisterError(f"register is missing column(s): {', '.join(missing)}")
        index = {COLUMNS[c]: header.index(c) for c in COLUMNS}
        out = []
        for n, values in enumerate(rows, start=2):
            cells = {k: _text(values[i]) if i < len(values) else None for k, i in index.items()}
            if all(v is None for v in cells.values()):
                continue
            sno = cells.pop("sno")
            if sno is None or not sno.isdigit():
                raise RegisterError(f"register row {n}: Sno is not a whole number")
            job = cells.pop("job_type")
            job_type = JobType(job) if job in {j.value for j in JobType} else None
            if job is not None and job_type is None:
                log.warning("register row %d: unrecognized JobType value", n)
            out.append(
                RegisterRow(
                    sno=int(sno),
                    candidate_name=cells.pop("candidate_name") or "",
                    job_type=job_type,
                    **cells,
                )
            )
    finally:
        wb.close()
    return tuple(sorted(out, key=lambda r: r.sno))


LinkStatus = Literal["linked", "no_match", "ambiguous"]


@dataclass(frozen=True)
class LinkResult:
    status: LinkStatus
    row: RegisterRow | None
    score: float | None  # score of the linked row, or best score when not linked
    candidates: tuple[tuple[int, float], ...] = ()  # (sno, score) at or above threshold


def link_folder(folder_name: str, rows: Sequence[RegisterRow], threshold: float) -> LinkResult:
    """Link one folder to a register row by token-set ratio on normalized names.

    Accepted only if exactly one row scores at or above ``threshold``; two or more is
    ambiguous (this covers exact ties and near-ties).
    """
    key = name_key(folder_name)
    scored = sorted(
        ((round(fuzz.token_set_ratio(key, name_key(r.candidate_name)), 2), r) for r in rows),
        key=lambda t: (-t[0], t[1].sno),
    )
    if not scored:
        return LinkResult("no_match", None, None)
    above = [(s, r) for s, r in scored if s >= threshold]
    candidates = tuple((r.sno, s) for s, r in above)
    if len(above) == 1:
        score, row = above[0]
        return LinkResult("linked", row, score, candidates)
    if not above:
        return LinkResult("no_match", None, scored[0][0])
    return LinkResult("ambiguous", None, above[0][0], candidates)


@dataclass(frozen=True)
class FolderLink:
    link: LinkResult
    route_mismatch: bool  # linked row's Program Code differs from the route folder


@dataclass(frozen=True)
class LinkSummary:
    links: dict[str, FolderLink]  # raw folder name -> link
    rows_without_folder: tuple[RegisterRow, ...]  # rows of this route that no folder linked to
    rows_linked_twice: dict[int, tuple[str, ...]] = field(default_factory=dict)


def link_folders(
    folder_names: Sequence[str], rows: Sequence[RegisterRow], threshold: float, route: Route
) -> LinkSummary:
    links: dict[str, FolderLink] = {}
    by_row: dict[int, list[str]] = {}
    for folder in sorted(folder_names):
        res = link_folder(folder, rows, threshold)
        mismatch = res.row is not None and res.row.program_code != route.value
        links[folder] = FolderLink(res, mismatch)
        if res.row is not None:
            by_row.setdefault(res.row.sno, []).append(folder)
    without = tuple(r for r in rows if r.program_code == route.value and r.sno not in by_row)
    twice = {sno: tuple(f) for sno, f in sorted(by_row.items()) if len(f) > 1}
    return LinkSummary(links, without, twice)
