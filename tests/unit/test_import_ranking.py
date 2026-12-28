"""Import of a ranking workbook. The universities and ranks are invented."""

from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook

from autoscreen.rules.import_ranking import read_workbook, write_editions
from autoscreen.rules.tables import load_tables
from tests.unit.tables import REFERENCE

EDITIONS = [
    ("edition", "released", "ranked_count", "source", "check"),
    (2021, datetime(2020, 6, 10), 8, "made up", "x"),
    (2020, datetime(2019, 6, 19), 10, "made up", None),
]
RANKINGS = [
    ("edition", "rank", "rank_from", "rank_to", "university_id", "university")
    + ("name_in_edition", "country"),
    (2020, 1, 1, 1, "U1", "Wexmoor University (WU)", "Wexmoor College", "United Kingdom"),
    (2020, "5-6", 5, 6, "U2", "Northbay", "The Northbay", "Oman"),
    (2020, None, None, None, "U3", "Unranked", "Unranked", "Oman"),
    (2021, "5+", 5, 12, "U1", "Wexmoor University (WU)", "Wexmoor University", "United Kingdom"),
    (2021, "9+", 9, 12, "U2", "Northbay", "Northbay", "Oman"),
    (2021, 2, 2, 2, "U4", "Atlantis University", "Atlantis University", "Atlantis"),
]
ALIASES = [("name_key", "university_id"), ("wexmoor polytechnic", "U1")]


def workbook(path: Path, **changed: Any) -> Path:
    book = Workbook()
    sheets = {"Editions": EDITIONS, "Rankings": RANKINGS, "Name aliases": ALIASES}
    for name, rows in {**sheets, **changed}.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def test_import(tmp_path: Path) -> None:
    found = read_workbook(workbook(tmp_path / "w.xlsx"), "QS", REFERENCE)
    first, second = found.editions
    assert (first.year, first.released, first.size) == (2020, date(2019, 6, 19), 10)
    assert [(i.rank, i.country) for i in first.institutions] == [("1", "GB"), ("5-6", "OM")]
    # An open band ends at the last institution counted; one that starts after it is left out.
    assert [(i.rank, i.country) for i in second.institutions] == [("2", None), ("5-8", "GB")]
    assert (found.left_out, found.unknown_countries) == (2, ["Atlantis"])
    for name in ("Wexmoor College", "Wexmoor University", "WEXMOOR POLYTECHNIC"):
        assert [i.rank for i in first.named(name)] == ["1"], name

    paths = write_editions(found.editions, tmp_path / "rankings")
    assert [p.name for p in paths] == ["QS_2020.yaml", "QS_2021.yaml"]
    assert load_tables(tmp_path).editions == tuple(found.editions)
    with pytest.raises(ValueError, match="already in"):
        write_editions(found.editions, tmp_path / "rankings")


@pytest.mark.parametrize(
    ("changed", "message"),
    [
        ({"Rankings": [("edition", "rank")]}, "no column rank_from"),
        ({"Editions": [("edition",)]}, "no column released"),
    ],
)
def test_a_workbook_with_another_layout_is_refused(
    tmp_path: Path, changed: Any, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        read_workbook(workbook(tmp_path / "w.xlsx", **changed), "QS", REFERENCE)
