import csv
from pathlib import Path

from autoscreen.evaluate.report import summary, write_cells
from autoscreen.evaluate.score import Score, agreements, score
from autoscreen.evaluate.truth import Truth, TruthValue
from autoscreen.read.table import READ_FAILED, Row


def _score(first: dict[str, str], second: dict[str, str], truth: dict[str, str]) -> Score:
    rows = [
        Row("in/a.pdf", 1, role, "image", field, "", raw, "", "")
        for role, part in (("first", first), ("second", second))
        for field, raw in part.items()
    ]
    values: Truth = {
        ("a.pdf", 1): {f: TruthValue((v,) if v else (), False) for f, v in truth.items()}
    }
    return score(rows, values)


def _agreed(result: Score) -> dict[str, str]:
    return {a.field: a.kind for a in agreements(result.cells)}


def test_wrong_is_invented_or_misread() -> None:
    result = _score(
        {"gpa": "3.1", "nationality": "Omani", "major": "Art"},
        {},
        {"gpa": "3.7", "nationality": ""} | {"major": "Art"},
    )
    assert {c.field: c.kind for c in result.cells if c.role == "first"} == {
        "gpa": "misread",
        "nationality": "invented",
        "major": "right",
    }


def test_agreement_on_one_value() -> None:
    first = {"civil_id_number": "55", "gpa": "3.1", "award_date": "1 June 2020", "major": "Art"}
    second = {"civil_id_number": "٥٥", "gpa": "3.10", "award_date": "2020-06-01", "major": "ART"}
    truth = {"civil_id_number": "", "gpa": "3.7", "award_date": "01/06/2020", "major": "Art"}
    assert _agreed(_score(first, second, truth)) == {
        "civil_id_number": "invented",
        "gpa": "misread",
        "award_date": "right",
        "major": "right",
    }


def test_no_agreement_when_different_or_only_one_or_failed() -> None:
    truth = {"gpa": "3.7", "nationality": "", "major": "Art"}
    differ = _score({"gpa": "3.1", "nationality": "x"}, {"gpa": "3.2", "nationality": ""}, truth)
    assert _agreed(differ) == {}
    assert _agreed(_score({"gpa": "3.1"}, {READ_FAILED: ""}, truth)) == {}


def test_phrases_agree_when_one_holds_the_other_and_the_worse_outcome_counts() -> None:
    first, second = {"major": "Applied Art"}, {"major": "Art"}
    assert _agreed(_score(first, second, {"major": "Art"})) == {"major": "partial"}
    assert _agreed(_score(first, second, {"major": "Applied"})) == {"major": "misread"}
    names = _score({"holder_name_en": "A B"}, {"holder_name_en": "B"}, {"holder_name_en": "C"})
    assert _agreed(names) == {}


def test_the_image_reading_of_an_arabic_page_is_not_a_reading_that_agrees() -> None:
    rows = [
        Row("a.pdf", 1, role, "arabic", "gpa", "", raw, "", "")
        for role, raw in (("first", "3.1"), ("image_reading_1", "3.2"), ("second", "3.2"))
    ]
    truth: Truth = {("a.pdf", 1): {"gpa": TruthValue(("3.7",), False)}}
    assert agreements(score(rows, truth).cells) == ()


def test_report_shows_counts_and_the_file_shows_where(tmp_path: Path) -> None:
    result = _score(
        {"civil_id_number": "5551234", "gpa": "3.1"},
        {"civil_id_number": "5551234", "gpa": "3.7"},
        {"civil_id_number": "", "gpa": "3.7"},
    )
    text = summary(result)
    assert "5551234" not in text and "a.pdf" not in text
    lines = [" ".join(line.split()) for line in text.splitlines()]
    assert "first 0 0 2 0 0 1 1" in lines  # ..., of wrong: invented, misread
    assert "all pages 0 0 1 0" in lines  # agreed: right, partial, invented, misread
    assert "civil_id_number 0 0 1 0" in lines

    path = tmp_path / "s.csv"
    write_cells(path, result)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert {(r["field"], r["role"], r["wrong_kind"], r["both_agree"]) for r in rows} == {
        ("civil_id_number", "first", "invented", "y"),
        ("civil_id_number", "second", "invented", "y"),
        ("gpa", "first", "misread", ""),
        ("gpa", "second", "", ""),
    }
