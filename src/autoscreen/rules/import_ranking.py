"""Turn a workbook of ranking editions into the files in config/reference/rankings/.

Sheets, as in the QS workbook the project owner supplied on 28 December 2026:
  Editions      edition, released, ranked_count, source
  Rankings      edition, rank_from, rank_to, university_id, university, name_in_edition, country
  Name aliases  name_key, university_id
Other columns are ignored. Each edition becomes one file.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, NamedTuple

import yaml
from openpyxl import load_workbook

from autoscreen.reference import Reference
from autoscreen.rules.tables import Edition, RankedInstitution, institution_key

_COLUMNS = {
    "Editions": ("edition", "released", "ranked_count", "source"),
    "Rankings": (
        *("edition", "rank_from", "rank_to", "university_id"),
        *("university", "name_in_edition", "country"),
    ),
    "Name aliases": ("name_key", "university_id"),
}


class Imported(NamedTuple):
    editions: list[Edition]
    left_out: int  # without a rank, or ranked after the institutions that the edition counts
    unknown_countries: list[str]  # not in countries.yaml, so they never match


def _rows(book: Any, sheet: str) -> list[dict[str, Any]]:
    if sheet not in book.sheetnames:
        raise ValueError(f"the workbook has no sheet '{sheet}'")
    rows = book[sheet].iter_rows(values_only=True)
    header = list(next(rows, ()))
    if missing := [c for c in _COLUMNS[sheet] if c not in header]:
        raise ValueError(f"sheet '{sheet}' has no column {', '.join(missing)}")
    return [dict(zip(header, r, strict=True)) for r in rows if any(c is not None for c in r)]


def read_workbook(path: Path, ranking: str, ref: Reference) -> Imported:
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        about, ranks, aliases = (_rows(book, sheet) for sheet in _COLUMNS)
    finally:
        book.close()
    names: dict[str, set[str]] = {}
    for a in aliases:
        names.setdefault(a["university_id"], set()).add(str(a["name_key"]))
    for r in ranks:
        names.setdefault(r["university_id"], set()).update(
            institution_key(str(r[c])) for c in ("university", "name_in_edition")
        )
    unknown = sorted({str(r["country"]) for r in ranks if ref.country(str(r["country"])) is None})
    editions, left_out = [], 0
    for e in sorted(about, key=lambda e: int(e["edition"])):
        size = int(e["ranked_count"])
        listed: list[RankedInstitution] = []
        for r in (r for r in ranks if r["edition"] == e["edition"]):
            if r["rank_from"] is None or int(r["rank_from"]) > size:
                left_out += 1
                continue
            best, worst = int(r["rank_from"]), min(int(r["rank_to"]), size)
            listed.append(
                RankedInstitution(
                    names=tuple(sorted(names[r["university_id"]])),
                    country=ref.country(str(r["country"])),
                    rank=str(best) if best == worst else f"{best}-{worst}",
                )
            )
        editions.append(
            Edition.model_validate(
                {
                    "ranking": ranking,
                    "year": int(e["edition"]),
                    "released": _day(e["released"]),
                    "size": size,
                    "source": f"{path.name}: {e['source']}",
                    "institutions": sorted(listed, key=lambda i: (i.span, i.names)),
                }
            )
        )
    return Imported(editions, left_out, unknown)


def _day(value: Any) -> date | None:
    return value.date() if isinstance(value, datetime) else value


def write_editions(editions: list[Edition], folder: Path) -> list[Path]:
    """An existing file is never overwritten."""
    paths = [folder / f"{e.ranking}_{e.year}.yaml" for e in editions]
    if taken := [p.name for p in paths if p.exists()]:
        raise ValueError(f"already in {folder}: {', '.join(taken)}. Remove them first")
    folder.mkdir(parents=True, exist_ok=True)
    for path, e in zip(paths, editions, strict=True):
        head = {"ranking": e.ranking, "year": e.year, "released": e.released, "size": e.size}
        lines = [yaml.safe_dump({**head, "source": e.source}, sort_keys=False), "institutions:\n"]
        for i in e.institutions:
            flat = yaml.safe_dump(
                {"names": list(i.names), "country": i.country, "rank": i.rank},
                default_flow_style=True, sort_keys=False, allow_unicode=True, width=10**6,
            )  # fmt: skip
            lines.append(f"  - {flat}")
        path.write_text("".join(lines), encoding="utf-8")
    return paths
