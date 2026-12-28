from decimal import Decimal

import pytest

from autoscreen.normalize.dates import complete_date, year_only
from autoscreen.normalize.numbers import gpa, number, scale
from autoscreen.normalize.text import holds, plain, scripts


def test_plain_drops_marks_digits_script_and_spacing() -> None:
    assert plain("  جيـد   جداً ") == "جيد جدا"
    assert plain("٣٫٢٥") == "3٫25"
    assert plain("Very\nGOOD") == "very good"


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Omani", {"LATIN"}),
        ("عماني", {"ARABIC"}),
        ("3.4 / 4", set()),
        ("BA بكالوريوس", {"LATIN", "ARABIC"}),
    ],
)
def test_scripts(text: str, want: set[str]) -> None:
    assert scripts(text) == want


@pytest.mark.parametrize(
    ("text", "day", "year"),
    [
        ("15/06/2018 م", "2018-06-15", None),
        ("2018/06/05", "2018-06-05", None),
        ("(2012)", None, "2012"),
        ("June 2018", None, None),
        ("1439", None, None),
        ("1439/10/01 ه الموافق 2018/06/15", "2018-06-15", None),
        ("1 may 2020 to 2 may 2021", None, None),
    ],
)
def test_dates(text: str, day: str | None, year: str | None) -> None:
    assert (complete_date(plain(text)), year_only(plain(text))) == (day, year)


def test_numbers() -> None:
    assert number("82%") == 82
    assert number("very good") is None
    assert gpa("3.10 out of 4.00") == (Decimal("3.10"), 4)
    assert gpa(plain("٣٫١٠ من ٤")) == (Decimal("3.10"), 4)
    assert gpa("3.10") == (Decimal("3.10"), None)
    # A percentage beside the result out of 4 is left out.
    both = ("82% (3.28 / 4.00)", "3.28/4 (82%)", "82.5 % - 3.28 out of 4.00", "82%, 3.28 / 4")
    assert {gpa(t) for t in both} == {(Decimal("3.28"), 4)}
    assert gpa("82%") == (82, None)
    assert gpa("82 / 100") == (82, 100)
    assert gpa("82% (4.10 / 5.00)")[0] is None
    assert scale("out of 4.00") == scale("/4") == scale("4.0") == 4


def test_holds_needs_whole_words_in_order() -> None:
    assert holds("bachelor", "bachelor of science")
    assert not holds("art", "smart systems")
    assert not holds("", "anything")
