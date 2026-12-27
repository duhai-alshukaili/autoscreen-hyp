from pathlib import Path

import openpyxl
import pytest

from autoscreen.ingest.register import (
    RegisterError,
    link_folder,
    link_folders,
    read_register,
)
from autoscreen.models import JobType, RegisterRow, Route

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def row(sno: int, name: str, program: str = "LECTURER_PREP") -> RegisterRow:
    return RegisterRow(sno=sno, candidate_name=name, program_code=program)


def test_read_fixture_register() -> None:
    rows = read_register(FIXTURES / "applicants.xlsx")
    assert [r.sno for r in rows] == list(range(1, 10))
    r1 = rows[0]
    assert r1.register_id == "99000101"
    assert r1.english_self_reported == "7"
    assert r1.job_type is JobType.LECTURER_PREPARING
    assert r1.program_code == "LECTURER_PREP"
    assert rows[2].english_self_reported is None  # empty cell
    assert rows[1].english_self_reported == "6.5"


def test_missing_column_is_an_error(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Sno", "Candidate Name"])
    ws.append([1, "X"])
    p = tmp_path / "r.xlsx"
    wb.save(p)
    with pytest.raises(RegisterError, match="ID"):
        read_register(p)


def test_exact_match() -> None:
    res = link_folder(
        "Hamad Saif Al Wardi", [row(1, "Hamad Saif Al Wardi"), row(2, "Other Person")], 90
    )
    assert res.status == "linked" and res.row is not None and res.row.sno == 1
    assert res.score == 100


def test_double_space_variant() -> None:
    res = link_folder("Hamad  Saif Al Wardi", [row(1, "Hamad Saif Al Wardi")], 90)
    assert res.status == "linked" and res.score == 100


def test_transliteration_above_threshold() -> None:
    res = link_folder("Mohamed Saeed Al Ghafri", [row(7, "Mohammed Saeed Al Ghafri")], 90)
    assert res.status == "linked"
    assert res.score is not None and 90 <= res.score < 100


def test_transliteration_below_threshold() -> None:
    res = link_folder("Aysha Saleem Al Kindi", [row(3, "Aisha Salim Al Kindi")], 90)
    assert res.status == "no_match"
    assert res.row is None
    assert res.score is not None and res.score < 90  # best score still recorded


def test_two_candidates_tying() -> None:
    rows = [row(1, "Aisha Salim Al Kindi"), row(2, "Salim Al Kindi")]
    res = link_folder("Salim Al Kindi", rows, 90)
    assert res.status == "ambiguous"
    assert res.row is None
    assert [c[0] for c in res.candidates] == [1, 2]


def test_two_candidates_above_threshold_not_tied_is_still_ambiguous() -> None:
    rows = [row(1, "Mohammed Saeed Al Ghafri"), row(2, "Mohamed Saeed Al Ghafri")]
    res = link_folder("Mohamed Saeed Al Ghafri", rows, 90)
    assert res.status == "ambiguous"


def test_link_folders_route_mismatch_rows_without_folder_and_double_links() -> None:
    rows = [
        row(1, "Hamad Saif Al Wardi"),
        row(2, "Maryam Khalfan Al Sinawi", "INTERNAL_REPLACEMENT"),
        row(3, "Nasra Juma Al Hadhrami"),
        row(4, "Khalid Rashid Al Shidi", "INTERNAL_REPLACEMENT"),
    ]
    out = link_folders(
        ["Hamad  Saif Al Wardi", "Maryam Khalfan Al Sinawi", "Hamad Saif Al-Wardi"],
        rows,
        threshold=90,
        route=Route.LECTURER_PREP,
    )
    assert out.links["Maryam Khalfan Al Sinawi"].route_mismatch is True
    assert out.links["Hamad  Saif Al Wardi"].route_mismatch is False
    # Row 3 belongs to this route and has no folder. Row 4 is another route's business.
    assert [r.sno for r in out.rows_without_folder] == [3]
    # Two folders resolve to row 1.
    assert out.rows_linked_twice == {1: ("Hamad  Saif Al Wardi", "Hamad Saif Al-Wardi")}
