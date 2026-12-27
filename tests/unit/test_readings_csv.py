import json
from pathlib import Path

import pytest

from autoscreen.models import PageReading, PageValues, ReadingRole, ReadingRoute, ReadOutcome
from autoscreen.read.table import COLUMNS, READ_FAILED, Row, load_rows, rows_of, write_rows
from tests.unit.page_values import degree, page_values, value


def _reading(values: dict[str, object] | None) -> PageReading:
    return PageReading(
        file_id="F1",
        page=2,
        role=ReadingRole.FIRST,
        route=ReadingRoute.IMAGE,
        models={},
        prompt_versions={},
        values=PageValues.model_validate_json(json.dumps(values)) if values else None,
        outcome=ReadOutcome.OK if values else ReadOutcome.READ_FAILED,
    )


def test_one_row_per_field() -> None:
    values = page_values(
        civil_id_number=value("٩٩٠٠٠١٠١", "الرقم المدني"),
        other_id_numbers=[value("1", "Student No"), value("2"), value(None, "Passport")],
        degrees=[degree(gpa="3.30"), degree("MASTER", gpa="3.50")],
        mrz_lines=["AB<<"],
    )
    rows = rows_of("a/b.pdf", _reading(values), ("low_resolution",))
    cells = [(r.field, r.degree_index, r.raw, r.label) for r in rows]
    assert ("doc_type", "", "DEGREE_CERTIFICATE", "") in cells
    assert ("civil_id_number", "", "٩٩٠٠٠١٠١", "الرقم المدني") in cells
    assert ("other_id_numbers", "", "1", "Student No") in cells
    assert ("other_id_numbers", "", "2", "") in cells
    assert len([c for c in cells if c[0] == "other_id_numbers"]) == 2  # a null is no number
    assert ("mrz_lines", "", "AB<<", "") in cells
    assert ("gpa", "1", "3.30", "") in cells and ("gpa", "2", "3.50", "") in cells
    assert ("degree_level", "2", "MASTER", "") in cells
    assert ("english_test.overall", "", "", "") in cells  # null is stated
    assert {(r.file, r.page, r.role, r.route, r.flags) for r in rows} == {
        ("a/b.pdf", 2, "first", "image", "low_resolution")
    }


def test_page_without_a_degree_still_states_the_fields() -> None:
    rows = rows_of("x", _reading(page_values()), ())
    assert [(r.degree_index, r.raw) for r in rows if r.field == "gpa"] == [("", "")]


def test_failed_reading_is_one_row_that_says_so() -> None:
    (row,) = rows_of("x", _reading(None), ("cut_off",))
    assert (row.field, row.raw, row.flags) == (READ_FAILED, "", "cut_off")


def test_round_trip(tmp_path: Path) -> None:
    out = tmp_path / "r.csv"
    rows = [Row("شهادة, 1.pdf", 1, "first", "image", "major", "1", 'a "b"\nc', "التخصص", "")]
    write_rows(out, rows)
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")  # so that Excel shows Arabic
    assert out.read_text("utf-8-sig").splitlines()[0] == ",".join(COLUMNS)
    assert load_rows(out) == rows
    with pytest.raises(FileExistsError):
        write_rows(out, rows)
