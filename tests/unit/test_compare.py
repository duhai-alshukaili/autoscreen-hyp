"""Agreement, checks and confidence on one page (docs/specs/03-cross-check.md)."""

import json
from datetime import date
from typing import Any

import pytest

from autoscreen.models import (
    Confidence,
    FieldValue,
    PageReading,
    PageValues,
    ReadingRole,
    ReadingRoute,
    ReadOutcome,
)
from autoscreen.settings import Settings
from autoscreen.verify import compare as cmp
from autoscreen.verify.compare import Known, PageInput
from tests.unit.page_values import DEGREE_FIELDS, page_values, value
from tests.unit.tables import REFERENCE

HIGH, MEDIUM, LOW, CONFLICT = Confidence
IELTS_FIELDS = ("name", "overall", "listening", "reading", "writing", "speaking", "test_date")
Values = dict[str, Any]


def deg(level: str | None = "BACHELOR", **raw: Any) -> Values:
    """Values given as text, or as (text, label)."""
    pairs = {k: v if isinstance(v, tuple) else (v, None) for k, v in raw.items()}
    return {
        "degree_level": level,
        **{f: value(*pairs.get(f, (None, None))) for f in DEGREE_FIELDS},
    }


def ielts(**raw: str) -> Values:
    names = (*IELTS_FIELDS, "module", "is_ukvi")
    return {"doc_type": "IELTS_TRF", "english_test": {n: value(raw.get(n)) for n in names}}


def reading(
    role: str, values: Values | None, route: str = "image", model: str | None = None
) -> PageReading:
    made = None
    if values is not None:
        made = PageValues.model_validate_json(json.dumps(page_values(**values)))
    return PageReading(
        file_id="F1",
        page=1,
        role=ReadingRole(role),
        route=ReadingRoute(route),
        models={model or role: "digest"},
        prompt_versions={},
        values=made,
        outcome=ReadOutcome.OK if made else ReadOutcome.READ_FAILED,
    )


@pytest.fixture
def check(settings: Settings) -> Any:
    def run(
        first: Values | None,
        second: Values | None,
        civil_id: str | None = None,
        veto: bool = False,
        **page: Any,
    ) -> dict[str, FieldValue]:
        cfg = settings.model_copy(
            update={
                "arabic_route": settings.arabic_route.model_copy(
                    update={"first_reader_can_veto": veto}
                )
            }
        )
        route = page.pop("route", "image")
        third = page.pop("third", None)
        made = PageInput(
            file_id="F1",
            doc_id="F1#p1",
            page=1,
            first=reading("first", first, route, page.pop("model", None)),
            second=reading("second", second),
            third=reading("image_reading_1", third) if third else None,
            **page,
        )
        found, issues = cmp.page_values(made, Known(REFERENCE, cfg, date(2026, 1, 31), civil_id))
        run.issues = issues  # type: ignore[attr-defined]
        out = {}
        for v in found:
            key = (
                f"{v.degree_level}.{v.field}"
                if v.degree_level not in (None, "BACHELOR")
                else v.field
            )
            assert key not in out
            out[key] = v
        return out

    return run


def failed(v: FieldValue) -> set[str]:
    return {c.check_id for c in v.checks if not c.passed}


# --- agreement --------------------------------------------------------------


def test_agreement_ignores_case_diacritics_digit_script_and_date_form(check: Any) -> None:
    a = deg(major="Computer Science", classification="جيد جداً", award_date="15 June 2018")
    b = deg(major="COMPUTER  SCIENCE", classification="جيد جدا", award_date="١٥/٠٦/٢٠١٨ م")
    got = check({"degrees": [a]}, {"degrees": [b]})
    assert {v.confidence for v in got.values()} == {HIGH}
    assert got["award_date"].value == "2018-06-15"
    assert got["major"].first.raw == "Computer Science"


def test_disagreement_keeps_both_and_chooses_none(check: Any) -> None:
    got = check({"date_of_birth": value("01/02/1990")}, {"date_of_birth": value("07/02/1990")})
    dob = got["date_of_birth"]
    assert (dob.confidence, dob.value) == (CONFLICT, None)
    assert (dob.first.raw, dob.second.raw) == ("01/02/1990", "07/02/1990")


def test_one_null_is_medium_both_null_is_absent(check: Any) -> None:
    got = check({"nationality": value("Omani")}, {})
    assert (got["nationality"].confidence, got["nationality"].value) == (MEDIUM, "OM")
    assert set(got) == {"nationality"}


def test_failed_reading_is_flagged_and_never_absent(check: Any) -> None:
    for sides in (({"nationality": value("Omani")}, None), (None, {"nationality": value("Omani")})):
        got = check(*sides)["nationality"]
        assert got.confidence is MEDIUM and cmp.READING_FAILED in got.flags
    assert check(None, None) == {}


def test_one_title_inside_the_other_agrees_with_a_flag(check: Any) -> None:
    got = check(
        {"degrees": [deg(degree_title="Bachelor of Science", classification="Very good")]},
        {"degrees": [deg(degree_title="Bachelor", classification="Good")]},
    )
    assert got["degree_title"].confidence is HIGH
    assert got["degree_title"].flags == (cmp.PARTIAL,)
    assert (
        check({"holder_name_en": value("Test One")}, {"holder_name_en": value("Test")})[
            "holder_name_en"
        ].confidence
        is CONFLICT
    )


def test_arabic_and_its_translation_do_not_confirm_each_other(check: Any) -> None:
    got = check(
        {"nationality": value("عماني"), "degrees": [deg(major="نظم المعلومات")]},
        {"nationality": value("Omani"), "degrees": [deg(major="Information Systems")]},
    )
    for name in ("major", "nationality"):
        assert (got[name].confidence, got[name].flags) == (MEDIUM, (cmp.DIFFERENT_SCRIPT,))


def test_incomplete_date_is_kept_as_a_year(check: Any) -> None:
    got = check({"degrees": [deg(award_date="(2018)")]}, {"degrees": [deg(award_date="2018")]})
    assert (got["award_date"].value, got["award_date"].flags) == ("2018", (cmp.INCOMPLETE,))


# --- checks -----------------------------------------------------------------


def test_student_number_given_twice_as_civil_number_is_dropped(check: Any) -> None:
    both = {"civil_id_number": value("20190101", "Civil Number")}
    got = check(both, both, civil_id="99000101")["civil_id_number"]
    assert (got.value, got.confidence, failed(got)) == (None, LOW, {"CHK-CIVIL-ID"})
    assert [i.code for i in check.issues] == ["value_rejected"] * 2
    assert not any("20190101" in i.message for i in check.issues)


def test_civil_number_elsewhere_is_low_until_the_card_is_confirmed(check: Any) -> None:
    both = {"civil_id_number": value("99000101", "Civil Number")}
    assert check(both, both, civil_id="99000101")["civil_id_number"].confidence is HIGH
    got = check(both, both)["civil_id_number"]
    assert (got.confidence, got.flags) == (LOW, (cmp.ID_NOT_CONFIRMED,))
    card = {**both, "doc_type": "NATIONAL_ID"}
    assert check(card, card)["civil_id_number"].confidence is HIGH


@pytest.mark.parametrize(
    ("labels", "doc", "want"),
    [
        (("Semester 3 GPA", None), "TRANSCRIPT", LOW),
        ((None, "المعدل الفصلي"), "TRANSCRIPT", LOW),
        ((None, None), "TRANSCRIPT", LOW),
        (("cumulative_gpa", "3.42 / 4.00"), "TRANSCRIPT", LOW),
        (("Cumulative GPA", None), "TRANSCRIPT", HIGH),
        ((None, None), "DEGREE_CERTIFICATE", HIGH),
        (("Semester GPA", None), "DEGREE_CERTIFICATE", LOW),
    ],
)
def test_semester_gpa_is_never_high(
    check: Any, labels: tuple[str | None, str | None], doc: str, want: Confidence
) -> None:
    a, b = ({"doc_type": doc, "degrees": [deg(gpa=("3.42", x))]} for x in labels)
    assert check(a, b)["gpa"].confidence is want


def test_certificate_must_be_certain_for_a_gpa_without_label(check: Any) -> None:
    a = {"doc_type": "DEGREE_CERTIFICATE", "degrees": [deg(gpa="3.42")]}
    assert check(a, {**a, "doc_type": "TRANSCRIPT"})["gpa"].confidence is LOW


def test_a_rejected_reading_leaves_the_other_alone(check: Any) -> None:
    got = check(
        {"degrees": [deg(gpa="امتياز", classification="Regular")]},
        {"degrees": [deg(gpa=("3.5", "CGPA"), classification="Regular")]},
    )
    assert (got["gpa"].value, got["gpa"].confidence) == ("3.5", MEDIUM)
    assert (got["classification"].value, got["classification"].confidence) == (None, LOW)


def test_gpa_scale_printed_beside_the_gpa(check: Any) -> None:
    got = check(
        {"degrees": [deg(gpa=("3.10 out of 4.00", "CGPA"))]},
        {"degrees": [deg(gpa="3.10", gpa_scale="4.0")]},
    )
    assert (got["gpa"].value, got["gpa"].confidence) == ("3.1", HIGH)
    assert (got["gpa_scale"].value, got["gpa_scale"].confidence) == ("4", HIGH)
    assert cmp.SCALE_BESIDE in got["gpa_scale"].flags


def test_gpa_above_its_scale_is_rejected_and_percent_is_marked(check: Any) -> None:
    both = {"degrees": [deg(gpa=("4.2", "CGPA"), gpa_scale="4")]}
    assert check(both, both)["gpa"].value is None
    both = {"degrees": [deg(gpa=("82%", "Final average"))]}
    assert (check(both, both)["gpa"].value, check(both, both)["gpa"].scale) == ("82", "%")


def test_english_name_in_the_arabic_field_is_rejected_not_absent(check: Any) -> None:
    got = check({"holder_name_ar": value("Test One")}, {})["holder_name_ar"]
    assert (got.value, got.confidence, failed(got)) == (None, LOW, {"CHK-SCRIPT"})


def test_ielts_mean(check: Any) -> None:
    good = ielts(
        name="IELTS", overall="6.5", listening="6.5", reading="6.5", writing="6", speaking="7"
    )
    assert check(good, good)["english_test.overall"].confidence is HIGH
    bad = ielts(
        name="IELTS", overall="7.5", listening="6.5", reading="6.5", writing="6", speaking="7"
    )
    got = check(bad, bad)["english_test.overall"]
    assert (got.confidence, failed(got)) == (LOW, {"CHK-IELTS-MEAN"})
    # One complete reading that adds up is enough, whatever the other misread.
    slip = ielts(
        name="IELTS", overall="6.5", listening="4", reading="6.5", writing="6", speaking="7"
    )
    assert check(good, slip)["english_test.overall"].confidence is HIGH
    assert check(good, slip)["english_test.listening"].confidence is CONFLICT


def test_toefl_total_is_not_a_band(check: Any) -> None:
    toefl = {**ielts(name="TOEFL iBT", overall="95"), "doc_type": "TOEFL_REPORT"}
    assert check(toefl, toefl)["english_test.overall"].confidence is HIGH


def test_low_resolution_is_low(check: Any) -> None:
    both = {"doc_type": "NATIONAL_ID", "date_of_birth": value("01/02/1990")}
    got = check(both, both, flags=("low_resolution",))["date_of_birth"]
    assert (got.confidence, got.value, got.flags) == (LOW, "1990-02-01", ("low_resolution",))


# --- text routes ------------------------------------------------------------


def test_value_not_in_the_text_is_low(check: Any) -> None:
    text = "التخصص: نظم المعلومات"
    a = {"degrees": [deg(major="Information Systems", institution="نظم المعلومات")]}
    b = {"degrees": [deg(major="Information Systems")]}
    got = check(a, b, route="arabic", source_text=text)
    assert (got["major"].confidence, failed(got["major"])) == (LOW, {"CHK-GROUNDED"})
    assert got["institution"].confidence is MEDIUM
    assert got["degree_level"].confidence is HIGH
    with pytest.raises(ValueError, match="CHK-GROUNDED"):
        check(a, b, route="text_layer")


def test_label_not_in_the_text_is_low(check: Any) -> None:
    a = {"degrees": [deg(major=("فيزياء", "Major"))]}
    got = check(a, a, route="arabic", source_text="التخصص: فيزياء")
    assert failed(got["major"]) == {"CHK-LABEL"}


@pytest.mark.parametrize("veto", [False, True])
def test_third_reading(check: Any, veto: bool) -> None:
    page = {"degrees": [deg(major="فيزياء", institution="جامعة")]}
    own = {"degrees": [deg(major="كيمياء", institution="University")]}
    got = check(
        page, page, veto=veto, third=own, route="arabic", source_text="فيزياء جامعة", model="second"
    )
    major = got["major"]
    assert {cmp.THIRD_DIFFERS, cmp.SAME_MODEL} == set(major.flags)
    assert (major.confidence, major.third) == (CONFLICT if veto else HIGH, "كيمياء")
    assert got["institution"].confidence is HIGH  # another script says nothing


# --- degrees ----------------------------------------------------------------


def test_degrees_are_matched_by_level_not_by_order(check: Any) -> None:
    one, two = deg("BACHELOR", major="Art"), deg("MASTER", major="Law")
    got = check({"degrees": [one, two]}, {"degrees": [two, one]})
    assert (got["major"].value, got["MASTER.major"].value) == ("art", "law")
    assert {v.confidence for v in got.values()} == {HIGH}


def test_missing_level_is_never_guessed(check: Any) -> None:
    got = cmp.match_degrees(
        reading("first", {"degrees": [deg(None, major="Art")]}).values.degrees,  # type: ignore[union-attr]
        reading("second", {"degrees": [deg(major="Art")]}).values.degrees,  # type: ignore[union-attr]
    )
    assert [(a is None, b is None, sure) for a, b, sure in got] == [
        (True, False, False),
        (False, True, False),
    ]


def test_two_entries_at_one_level_are_single_readings(check: Any) -> None:
    a = [deg(major="Art"), deg(major="Law")]
    pairs = cmp.match_degrees(
        reading("first", {"degrees": a}).values.degrees,  # type: ignore[union-attr]
        reading("second", {"degrees": a[:1]}).values.degrees,  # type: ignore[union-attr]
    )
    assert len(pairs) == 3 and not any(sure for *_, sure in pairs)


def test_empty_and_repeated_entries_do_not_count(check: Any) -> None:
    a = deg(major="Art")
    got = check({"degrees": [deg(None), a, a]}, {"degrees": [a]})
    assert got["major"].confidence is HIGH


def test_level_seen_by_one_reader_only_is_medium(check: Any) -> None:
    got = check({"degrees": [deg(major="Art")]}, {})
    assert got["degree_level"].confidence is got["major"].confidence is MEDIUM
    assert got["major"].flags == ()
