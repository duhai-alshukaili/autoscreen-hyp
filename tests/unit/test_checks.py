from datetime import date
from decimal import Decimal

import pytest

from autoscreen.models import EnglishTestReading, ReadValue
from autoscreen.settings import Settings
from autoscreen.verify import checks
from tests.unit.tables import REFERENCE

TODAY = date(2026, 1, 31)


def rv(raw: str | None, label: str | None = None) -> ReadValue:
    return ReadValue(raw=raw, label=label)


@pytest.mark.parametrize(
    ("field", "label", "want"),
    [
        ("gpa", "Semester 3 GPA", False),
        ("gpa", "Cumulative GPA (CGPA):", True),
        ("gpa", "المعدل الفصلي", False),
        ("gpa", "Determined GPA", True),  # "term" only as a whole word
        ("award_date", "تاريخ الإصدار", False),
        ("award_date", "Date awarded", True),
        ("civil_id_number", "Student ID", False),
        ("civil_id_number", "الرقم الجامعي", False),
        ("civil_id_number", "Civil Number:", True),
        ("gpa", "cumulative_gpa", None),
        ("gpa", "3.42 / 4.00", None),
        ("gpa", None, None),
        ("major", "Semester", None),
    ],
)
def test_label_fits(field: str, label: str | None, want: bool | None) -> None:
    assert checks.label_fits(field, rv("1", label), REFERENCE) is want


def test_a_schema_name_is_no_label_but_gpa_is() -> None:
    assert checks.printed_label(rv("1", "award_or_graduation_date")) is None
    assert checks.printed_label(rv("1", "GPA")) == "gpa"


def test_grounding_ignores_diacritics_spacing_and_digit_script() -> None:
    text = "التخصص : نظم   المعلومات\nالتقدير: جيد جداً\nالمعدل ٣٫٢٥"
    for raw in ("نظم المعلومات", "جيد جدا", "3٫25"):
        assert checks.grounded(rv(raw), text)
    assert not checks.grounded(rv("Information Systems"), text)
    assert checks.label_in_text(rv("x", "التخصص"), text)
    assert not checks.label_in_text(rv("x", "Major"), text)
    assert checks.label_in_text(rv("x", None), text)
    assert checks.label_in_text(rv("x", "major"), text)  # the schema's own word, not a claim


@pytest.mark.parametrize(
    ("raw", "scale", "want"),
    [
        ("3.42", "4.00", True),
        ("4.00", "4.00", True),
        ("4.01", "4.00", False),
        ("امتياز", None, False),
        ("3.10 out of 4.00", None, True),
        ("5 / 4", None, False),
        ("82%", None, True),
        ("3.9", "First Class", True),
    ],
)
def test_gpa(raw: str, scale: str | None, want: bool) -> None:
    assert checks.gpa_is_number(raw, scale) is want


@pytest.mark.parametrize("raw", ["Regular", "Graduated", "Dean's List", "Full time"])
def test_not_a_class(raw: str) -> None:
    assert not checks.is_class(raw, REFERENCE)


def test_class_and_script() -> None:
    assert checks.is_class("جيد جداً", REFERENCE) and checks.is_class("VERY GOOD", REFERENCE)
    assert not checks.script_fits("holder_name_ar", "Salim")
    assert checks.script_fits("holder_name_ar", "سالم")
    assert not checks.script_fits("holder_name_en", "سالم")


@pytest.mark.parametrize(
    ("field", "raw", "want"),
    [
        ("date_of_birth", "31/01/2010", True),  # 16 today
        ("date_of_birth", "01/02/2010", False),
        ("date_of_birth", "01/02/1945", True),  # 80, and 81 tomorrow
        ("date_of_birth", "31/01/1945", False),
        ("award_date", "31/01/2026", True),
        ("award_date", "01/02/2026", False),
        ("award_date", "2030", None),
    ],
)
def test_dates_in_range(field: str, raw: str, want: bool | None, settings: Settings) -> None:
    assert checks.date_in_range(field, raw, TODAY, settings.checks) is want


def test_bands() -> None:
    assert [checks.band_in_range(b) for b in ("0", "9.0", "6.5", "6.3", "9.5", "x")] == [
        *(True, True, True, False, False, False)
    ]


@pytest.mark.parametrize(
    ("skills", "want"),
    [
        ("6.5 6.5 5 7", "6.5"),  # 6.25 goes up
        ("7 6.5 7 6.5", "7"),  # 6.75 goes up
        ("4 3.5 4 4", "4"),  # 3.875
        ("6.5 6.5 5.5 6", "6"),  # 6.125
        ("9 9 9 9", "9"),
    ],
)
def test_ielts_mean(skills: str, want: str) -> None:
    assert checks.ielts_overall([Decimal(s) for s in skills.split()]) == Decimal(want)


def test_ielts_mean_needs_all_five() -> None:
    names = ("listening", "reading", "writing", "speaking", "overall")
    empty = dict.fromkeys(EnglishTestReading.model_fields, rv(None))

    def fits(*bands: str | None) -> bool | None:
        given = {n: rv(b) for n, b in zip(names, bands, strict=True)}
        return checks.ielts_mean_fits(EnglishTestReading(**{**empty, **given}))

    assert fits("6", "6", "6", "6", "6.0") is True
    assert fits("6", "6", "6", "6", "6.5") is False
    assert fits("6", None, "6", "6", "6") is None
