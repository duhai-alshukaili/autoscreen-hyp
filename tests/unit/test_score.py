import pytest

from autoscreen.evaluate.score import Outcome, compare, score
from autoscreen.evaluate.truth import Truth, TruthProblem, TruthValue
from autoscreen.read.table import READ_FAILED, Row

RIGHT, PARTIAL, WRONG = Outcome.RIGHT, Outcome.PARTIAL, Outcome.WRONG


@pytest.mark.parametrize(
    ("field", "raw", "accepted", "want"),
    [
        ("civil_id_number", "٩٩ ٠٠٠ ١٠١", ("99000101",), RIGHT),
        ("civil_id_number", "990001010", ("99000101",), WRONG),
        ("classification", "جيد جداً", ("جيد جدا",), RIGHT),
        ("nationality", "OMANI", ("Omani",), RIGHT),
        ("nationality", "Oman", ("Omani",), WRONG),
        ("award_date", "15 June 2018", ("15/06/2018",), RIGHT),
        ("award_date", "2018-06-05", ("05/06/2018",), RIGHT),
        ("award_date", "05/06/2018", ("06/05/2018",), WRONG),
        ("award_date", "١٥/٠٦/٢٠١٨", ("2018-06-15",), RIGHT),
        ("award_date", "2018", ("15/06/2018",), WRONG),
        ("award_date", "June 2018", ("15/06/2018",), WRONG),
        ("award_date", "2018", ("2018",), RIGHT),
        ("gpa", "٣٫٢٥", ("3.25",), RIGHT),
        ("gpa", "4", ("4.00",), RIGHT),
        ("gpa", "82", ("82%",), RIGHT),
        ("gpa", "3.52", ("3.25",), WRONG),
        ("institution", "Wexmoor University, UK", ("Wexmoor University",), PARTIAL),
        ("degree_title", "Bachelor", ("Bachelor of Science",), PARTIAL),
        ("major", "Art", ("Smart Systems",), WRONG),
        ("major", "فيزياء", ("Physics", "فيزياء"), RIGHT),
        ("major", "Physics", ("فيزياء",), WRONG),
        ("nationality", "Omani citizen", ("Omani",), WRONG),
        ("major", "Physics", (), WRONG),
    ],
)
def test_compare(field: str, raw: str, accepted: tuple[str, ...], want: Outcome) -> None:
    assert compare(field, raw, accepted) is want


def _row(
    field: str,
    raw: str = "",
    index: str = "",
    role: str = "first",
    route: str = "image",
    file: str = "in/a.pdf",
    page: int = 1,
) -> Row:
    return Row(file, page, role, route, field, index, raw, "", "")


def _truth(**fields: str) -> Truth:
    values = {f: TruthValue((v,) if v else (), False) for f, v in fields.items()}
    return {("a.pdf", 1): values}


def _outcomes(rows: list[Row], truth: Truth) -> dict[tuple[str, str], str]:
    return {(c.role, c.field): c.outcome.value for c in score(rows, truth).cells}


def test_right_wrong_missed_absent() -> None:
    rows = [_row("nationality", "Omani"), _row("civil_id_number", "5"), _row("date_of_birth")]
    truth = _truth(nationality="Omani", civil_id_number="", date_of_birth="1/2/2000")
    assert _outcomes(rows, truth) == {
        ("first", "nationality"): "right",
        ("first", "civil_id_number"): "wrong",
        ("first", "date_of_birth"): "missed",
    }
    assert _outcomes([_row("nationality")], _truth(nationality="")) == {}


def test_optional_value_is_not_missed_but_can_be_wrong() -> None:
    truth: Truth = {("a.pdf", 1): {"nationality": TruthValue(("Omani",), True)}}
    assert _outcomes([_row("nationality")], truth) == {}
    assert _outcomes([_row(READ_FAILED)], truth) == {}
    assert _outcomes([_row("nationality", "x")], truth) == {("first", "nationality"): "wrong"}


def test_failed_page_is_unread_not_missed_or_absent() -> None:
    result = score([_row(READ_FAILED)], _truth(nationality="Omani", major=""))
    assert [(c.field, c.outcome.value) for c in result.cells] == [("nationality", "unread")]
    assert result.failed_pages == {"first": 1}


def test_highest_degree_is_compared_whatever_the_order() -> None:
    rows = [
        *(_row("degree_level", "MASTER", "1"), _row("gpa", "3.50", "1")),
        *(_row("degree_level", "BACHELOR", "2"), _row("gpa", "3.30", "2")),
    ]
    assert _outcomes(rows, _truth(gpa="3.50")) == {("first", "gpa"): "right"}
    assert _outcomes(rows, _truth(gpa="3.30")) == {("first", "gpa"): "wrong"}


def test_pages_are_counted_by_what_could_be_matched() -> None:
    rows = [_row("major", "x"), _row("major", "x", page=2), _row("major", "x", file="b.pdf")]
    truth = {**_truth(major="x"), ("c.pdf", 1): {"major": TruthValue(("x",), False)}}
    result = score(rows, truth)
    assert (result.pages, result.truth_pages_not_read, result.pages_without_truth) == (1, 1, 2)


def test_arabic_page_is_marked_for_every_role() -> None:
    rows = [
        _row("major", "x", route="arabic"),
        _row("major", "x", role="image_reading_1"),
        _row("major", "x", role="second"),
    ]
    assert {c.arabic for c in score(rows, _truth(major="x")).cells} == {True}


def test_two_files_with_one_name_stop() -> None:
    rows = [_row("major", "x"), _row("major", "y", file="other/a.pdf")]
    with pytest.raises(TruthProblem):
        score(rows, _truth(major="x"))
