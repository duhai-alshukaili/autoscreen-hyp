"""Stage 3 over several documents: ID card, machine-readable zone, conflicts and facts."""

from datetime import date
from typing import Any

import pytest

from autoscreen.models import (
    Applicant,
    ApplicantCheck,
    Confidence,
    DegreeFacts,
    RegisterRow,
    Route,
    SourceFile,
)
from autoscreen.settings import Settings
from autoscreen.verify.applicant import check_applicant
from autoscreen.verify.compare import PageInput
from tests.unit.page_values import value
from tests.unit.tables import REFERENCE
from tests.unit.test_compare import deg, ielts, reading
from tests.unit.test_documents import NEEDS
from tests.unit.test_mrz import LINES

HIGH, MEDIUM, LOW, CONFLICT = Confidence
NAME = "Hamad Saif Al Wardi"
GPA = ("3.42", "Cumulative GPA")


def card(**more: Any) -> dict[str, Any]:
    base = {
        "doc_type": "NATIONAL_ID",
        "holder_name_en": value(NAME),
        "civil_id_number": value("99000101", "Civil Number"),
        "date_of_birth": value("14/03/2001", "Date of birth"),
        "nationality": value("OMANI"),
    }
    return {**base, **more}


def paper(kind: str, *degrees: Any, **more: Any) -> dict[str, Any]:
    return {"doc_type": kind, "holder_name_en": value(NAME), "degrees": list(degrees), **more}


@pytest.fixture
def run(settings: Settings) -> Any:
    def go(*files: Any, assume_4: bool = False, flags: Any = (), **row: Any) -> ApplicantCheck:
        """Each file is a list of pages; a page is one answer for both readers, or a pair."""
        cfg = settings.model_copy(
            update={"checks": settings.checks.model_copy(update={"assume_gpa_scale_4": assume_4})}
        )
        sources, pages = [], {}
        for n, file in enumerate(files, start=1):
            fid = f"F{n}"
            sources.append(
                SourceFile(
                    file_id=fid, applicant_folder="x", rel_path=fid, sha256=fid, size=1,
                    ext="pdf", original_name=fid,
                )
            )  # fmt: skip
            pages[fid] = [
                PageInput(
                    fid, "", p, reading("first", a), reading("second", b),
                    flags=tuple(flags) if n == 1 else (),
                )
                for p, page in enumerate(file, start=1)
                for a, b in [page if isinstance(page, tuple) else (page, page)]
            ]  # fmt: skip
        applicant = Applicant(
            applicant_id="A1",
            route=Route.LECTURER_PREP,
            folder_name="x",
            files=tuple(sources),
            register_row=RegisterRow(sno=1, candidate_name=NAME, **row),
        )
        return check_applicant(applicant, pages, NEEDS, REFERENCE, cfg, date(2026, 1, 31))

    return go


def codes(result: ApplicantCheck) -> list[str]:
    return [i.code for i in result.issues]


def bachelor(result: ApplicantCheck) -> DegreeFacts:
    (degree,) = result.facts.degrees
    return degree


# --- civil number -----------------------------------------------------------


def test_student_number_is_dropped_by_the_id_card(run: Any) -> None:
    student = paper("TRANSCRIPT", deg(major="Art"), civil_id_number=value("20190101"))
    got = run([card()], [student])
    assert got.facts.identity.civil_id.value == "99000101"
    dropped = [v for v in got.values if v.field == "civil_id_number" and v.doc_id.startswith("F2")]
    assert [(v.value, v.confidence) for v in dropped] == [(None, LOW)]
    assert codes(got).count("value_rejected") == 2
    assert got.facts.conflicts == ()


def test_without_a_sure_card_other_civil_numbers_are_low(run: Any) -> None:
    letter = paper("GRADUATION_LETTER", civil_id_number=value("99000101", "Civil Number"))
    pair = (card(), card(civil_id_number=value("99000107")))
    got = run([pair], [letter])
    assert got.facts.identity.civil_id.confidence is CONFLICT
    assert [v.confidence for v in got.values if v.field == "civil_id_number"] == [CONFLICT, LOW]


def test_a_page_only_one_reader_calls_an_id_card_is_no_id_card(run: Any) -> None:
    page = card(civil_id_number=value("20190101"))
    got = run([(page, {**page, "doc_type": "TRANSCRIPT"})])
    assert got.facts.identity.civil_id is None and got.facts.identity.dob is None


# --- machine-readable zone --------------------------------------------------


def back(*lines: str) -> dict[str, Any]:
    return {"doc_type": "NATIONAL_ID", "mrz_lines": list(lines)}


def test_zone_settles_which_reading_is_right(run: Any) -> None:
    front = (card(date_of_birth=value("14/03/2007")), card(nationality=value(None)))
    got = run([front, (back(*LINES), back("OMAN"))]).facts.identity
    assert (got.dob.value, got.dob.confidence) == ("2001-03-14", HIGH)
    assert (got.nationality.value, got.nationality.confidence) == ("OM", HIGH)
    assert "confirmed_by_mrz" in got.dob.flags


def test_unclear_back_does_not_override_what_the_zone_confirms(run: Any) -> None:
    junk = {
        "civil_id_number": value(LINES[1]),
        "date_of_birth": value(LINES[0]),
        "nationality": value("XX901"),
    }
    other = {"civil_id_number": value("IDOMN99000101"), "nationality": value("HAMAD")}
    unclear = ({**back(*LINES), **junk}, {**back(*LINES), **other})
    got = run([card(), unclear])
    who = got.facts.identity
    assert (who.civil_id.value, who.dob.value, who.nationality.value) == (
        *("99000101", "2001-03-14"),
        "OM",
    )
    assert {who.civil_id.confidence, who.dob.confidence, who.nationality.confidence} == {HIGH}
    assert got.facts.conflicts == ()
    # The unclear readings stay visible, and without a valid zone they still raise a conflict.
    assert CONFLICT in {v.confidence for v in got.values if v.page == 2}
    no_zone = run([card(), tuple({**p, "mrz_lines": []} for p in unclear)])
    assert no_zone.facts.identity.nationality.confidence is CONFLICT


def test_clear_other_value_still_conflicts_with_the_zone(run: Any) -> None:
    got = run([card(), {**back(*LINES), "date_of_birth": value("01/01/1990")}])
    assert got.facts.identity.dob.confidence is CONFLICT
    assert [c.field for c in got.facts.conflicts] == ["date_of_birth"]


def test_zone_against_both_readings_is_a_conflict(run: Any) -> None:
    got = run([card(date_of_birth=value("15/03/2001")), back(*LINES)]).facts.identity.dob
    assert (got.value, got.confidence) == (None, CONFLICT)


@pytest.mark.parametrize("wrong", [LINES[1].replace("0103141", "0103151"), "O" + LINES[1][1:]])
def test_wrong_check_digit_means_the_zone_is_ignored(run: Any, wrong: str) -> None:
    got = run([card(date_of_birth=value("15/03/2001")), back(LINES[0], wrong)])
    assert got.facts.identity.dob.confidence is HIGH
    assert "mrz_ignored" in codes(got)


# --- small pictures ---------------------------------------------------------


def test_small_id_card_needs_another_document(run: Any) -> None:
    small = {"flags": ["low_resolution"]}
    test = {**ielts(name="IELTS"), "date_of_birth": value("14/03/2001")}
    letter = paper("GRADUATION_LETTER", civil_id_number=value("99000101", "Civil Number"))
    alone = run([card()], **small).facts.identity
    assert alone.dob.confidence is alone.civil_id.confidence is LOW
    helped = run([card()], [test], [letter], **small).facts.identity
    assert helped.dob.confidence is helped.civil_id.confidence is HIGH
    assert "confirmed_elsewhere" in helped.dob.flags
    cv = {**card(), "doc_type": "CV"}
    assert run([card()], [cv], **small).facts.identity.dob.confidence is LOW


# --- facts ------------------------------------------------------------------


def test_facts_come_only_from_suitable_pages(run: Any) -> None:
    cv = paper("CV", deg(major="Law"), nationality=value("Omani"))
    got = run([cv]).facts
    assert got.identity.nationality is None and got.degrees == ()


def test_another_page_can_raise_a_conflict(run: Any) -> None:
    certificate = paper("DEGREE_CERTIFICATE", deg(major="Art"), nationality=value("United Kingdom"))
    got = run([card()], [certificate])
    assert got.facts.identity.nationality.confidence is CONFLICT
    assert [c.field for c in got.facts.conflicts] == ["nationality"]
    assert "document_conflict" in codes(got)
    # One reader alone, on a page that may not supply the fact, does not.
    got = run([card()], [(certificate, paper("DEGREE_CERTIFICATE", deg(major="Art")))])
    assert got.facts.identity.nationality.confidence is HIGH


def test_two_documents_that_agree(run: Any) -> None:
    test = {**ielts(name="IELTS"), "date_of_birth": value("14 March 2001")}
    dob = run([card()], [test]).facts.identity.dob
    assert ("CHK-CROSS-DOC", True) in [(c.check_id, c.passed) for c in dob.checks]


def test_birth_date_falls_back_to_the_test_report(run: Any) -> None:
    test = {**ielts(name="IELTS"), "date_of_birth": value("14/03/2001")}
    unread = card(date_of_birth=value(None))
    assert run([unread], [test]).facts.identity.dob.value == "2001-03-14"
    # An uncertain card that does not show the same date is not passed over in silence.
    other = (card(date_of_birth=value("15/03/2001")), unread)
    assert run([other], [test]).facts.identity.dob.confidence is CONFLICT


def test_semester_gpa_page_does_not_hide_the_cumulative_gpa(run: Any) -> None:
    pages = [
        paper("TRANSCRIPT", deg(gpa="3.21", gpa_scale="4.00")),
        paper("TRANSCRIPT", deg(gpa=GPA, gpa_scale="4.00")),
    ]
    got = bachelor(run(pages))
    assert (got.gpa_raw.value, got.gpa_raw.confidence, got.gpa_4) == ("3.42", HIGH, 3.42)


def test_gpa_on_two_documents_must_agree(run: Any) -> None:
    transcript = paper("TRANSCRIPT", deg(gpa=GPA, gpa_scale="4"))
    certificate = paper("DEGREE_CERTIFICATE", deg(gpa="3.24", gpa_scale="4"))
    got = bachelor(run([transcript], [certificate]))
    assert (got.gpa_raw.confidence, got.gpa_4) == (CONFLICT, None)


@pytest.mark.parametrize(
    ("fields", "assume", "want"),
    [
        ({"gpa": GPA, "gpa_scale": "4.00"}, False, 3.42),
        ({"gpa": GPA}, False, None),
        ({"gpa": GPA}, True, 3.42),
        ({"gpa": ("4.42", "CGPA")}, True, None),
        ({"gpa": GPA, "gpa_scale": "5.00"}, True, None),
        ({"gpa": ("82%", "Average")}, True, None),
        ({"classification": "First Class Honours"}, True, None),
    ],
)
def test_gpa_on_a_scale_of_four(run: Any, fields: Any, assume: bool, want: float | None) -> None:
    degree = bachelor(run([paper("TRANSCRIPT", deg(**fields))], assume_4=assume))
    assert degree.gpa_4 == want
    if assume and want:
        assert "scale_assumed" in degree.gpa_raw.flags


def test_scale_seen_by_one_reader_is_not_assumed_away(run: Any) -> None:
    pair = (paper("TRANSCRIPT", deg(gpa=GPA, gpa_scale="5")), paper("TRANSCRIPT", deg(gpa=GPA)))
    assert bachelor(run([pair], assume_4=True)).gpa_4 is None


def test_year_agrees_with_a_full_date(run: Any) -> None:
    full, year = deg(award_date="20/06/2023"), deg(award_date="2023")
    got = bachelor(run([paper("DEGREE_CERTIFICATE", full)], [paper("TRANSCRIPT", year)]))
    assert (got.award_date.value, got.award_date.confidence) == ("2023-06-20", HIGH)


def test_arabic_and_english_documents_do_not_contradict(run: Any) -> None:
    got = run(
        [paper("DEGREE_CERTIFICATE", deg(major="فيزياء"))],
        [paper("TRANSCRIPT", deg(major="Physics"))],
    )
    assert got.facts.conflicts == ()


def test_equivalency(run: Any) -> None:
    degree = paper("DEGREE_CERTIFICATE", deg("MASTER", major="Art"))
    decision = paper("EQUIVALENCY", deg("MASTER", major="Art"))
    assert bachelor(run([degree])).has_equivalency is False
    assert bachelor(run([degree], [decision])).has_equivalency is True
    unsure = (decision, {**decision, "doc_type": "UNKNOWN"})
    assert bachelor(run([degree], [unsure])).has_equivalency is None


def test_document_in_another_name_blocks(run: Any) -> None:
    other = paper("TRANSCRIPT", deg(major="Art"), holder_name_en=value("Someone Else Entirely"))
    got = run([card()], [other])
    assert [i.severity.value for i in got.issues if i.code == "name_mismatch"] == ["block"]
    assert not any("Someone" in i.message or NAME in i.message for i in got.issues)
    same = paper("TRANSCRIPT", deg(major="Art"), holder_name_en=value("HAMAD SAIF AL-WARDI"))
    assert "name_mismatch" not in codes(run([card()], [same]))


def test_register_is_only_compared(run: Any) -> None:
    test = ielts(name="IELTS", overall="6.5")
    got = run([card()], [test], register_id="99000120", english_self_reported="6.5").facts
    assert (got.register_checks.civil_id_agrees, got.register_checks.english_agrees) == (
        False,
        True,
    )
    assert got.identity.civil_id.confidence is HIGH
    assert run([card()]).facts.register_checks.english_agrees is None


def test_failed_pages_stay_visible(run: Any) -> None:
    got = run([(None, None)], [card()])
    assert got.inventory.unknowns == ("F1#p1-1",)
    assert got.facts.identity.dob.confidence is HIGH


# --- facts for the rules ----------------------------------------------------


def test_ukvi_is_taken_from_any_field_that_names_it(run: Any) -> None:
    named = ielts(name="IELTS for UKVI", overall="7.0")
    marked = ielts(name="IELTS", is_ukvi="IELTS for UKVI", overall="7.0")
    silent = ielts(name="IELTS", overall="7.0")

    def ukvi(*pair: Any) -> Any:
        return run([pair]).facts.english[0].is_ukvi

    both = ukvi(named, marked)
    assert (both.value, both.confidence) == ("ukvi", HIGH)
    assert both.first.raw == both.second.raw == "IELTS for UKVI"
    assert ukvi(named, silent).confidence is MEDIUM
    assert ukvi(silent, silent) is None


OTHER, IELTS, TOEFL = "OTHER_CERT", "IELTS_TRF", "TOEFL_REPORT"
PTE, UNSURE = [("PTE", "62")], [(None, "62")]


@pytest.mark.parametrize(
    ("first", "second", "want"),
    [
        ((OTHER, "PTE Academic"), (OTHER, "Pearson Test of English Academic"), PTE),
        # Seen with the real models: the page type is wrong, the printed name is right.
        ((TOEFL, "Pearson Test of English"), ("UNKNOWN", "Pearson Test of English"), PTE),
        ((TOEFL, "PTE Academic"), (TOEFL, "PTE Academic"), PTE),
        ((TOEFL, "PTE Academic"), (OTHER, "PTE Academic"), PTE),
        ((OTHER, "PTE Academic"), (OTHER, "C1 Advanced"), UNSURE),
        ((OTHER, "PTE Academic"), (OTHER, None), UNSURE),
        ((TOEFL, "PTE Academic"), (TOEFL, None), UNSURE),
        ((TOEFL, "Duolingo English Test"), (TOEFL, "Duolingo English Test"), UNSURE),
        ((TOEFL, None), ("UNKNOWN", None), UNSURE),
        ((TOEFL, "TOEFL iBT"), (TOEFL, None), [("TOEFL", "62")]),
        ((TOEFL, None), (TOEFL, None), [("TOEFL", "62")]),
        ((OTHER, "ICDL"), (OTHER, "ICDL"), []),
        (("CV", "PTE Academic"), ("CV", "PTE Academic"), []),
    ],
)
def test_the_printed_name_decides_which_test_it_is(
    run: Any, first: Any, second: Any, want: Any
) -> None:
    def page(kind: str, name: str | None) -> Any:
        named = {"name": name} if name else {}
        return {**ielts(**named, overall="62"), "doc_type": kind}

    english = run([(page(*first), page(*second))]).facts.english
    assert [(e.test, e.overall.value) for e in english] == want


@pytest.mark.parametrize(
    ("transcript", "certificate", "want"),
    [
        # each: GPA and scale as the two readers give them; then value, scale, gpa_4, confidence
        ((("3.28", "4.00"),) * 2, "82%", ("3.28", "4", 3.28, HIGH)),
        ((("2.80", "4.00"), ("70% (2.80 / 4.00)", "4.00")), "70%", ("2.8", "4", 2.8, HIGH)),
        # One reader copied the percentage: one reading of the GPA is not enough, and the
        # percentage on the certificate does not take its place.
        ((("3.28", "4.00"), ("82%", "4.00")), "82%", ("3.28", "4", None, MEDIUM)),
        ((("82%", None),) * 2, "82%", ("82", "%", None, HIGH)),
    ],
)
def test_the_printed_gpa_out_of_4_comes_before_a_percentage(
    run: Any, transcript: Any, certificate: str, want: Any
) -> None:
    def marks(gpa: str, scale: str | None) -> Any:
        return paper("TRANSCRIPT", deg(gpa=(gpa, "Cumulative GPA"), gpa_scale=scale))

    first, second = transcript
    files = (
        [(marks(*first), marks(*second))],
        [paper("DEGREE_CERTIFICATE", deg(gpa=certificate))],
    )
    for order in (files, files[::-1]):
        got = run(*order)
        d = bachelor(got)
        assert (d.gpa_raw.value, d.gpa_scale, d.gpa_4, d.gpa_raw.confidence) == want
        assert got.facts.conflicts == ()


def test_a_transcript_alone_proves_no_award(run: Any) -> None:
    paper_only = bachelor(run([paper("TRANSCRIPT", deg(major="Art"))]))
    assert paper_only.level_evidence.confidence is HIGH and paper_only.award_evidence is None
    certificate = paper("DEGREE_CERTIFICATE", deg(major="Art"))
    assert bachelor(run([certificate])).award_evidence.confidence is HIGH


def test_the_decision_itself_is_the_evidence(run: Any) -> None:
    got = bachelor(
        run(
            [paper("DEGREE_CERTIFICATE", deg(major="Art"))],
            [paper("EQUIVALENCY", deg(major="Art"))],
        )
    )
    assert got.has_equivalency is True
    assert got.equivalency_evidence.doc_id.startswith("F2")


def test_two_names_of_one_test_agree(run: Any) -> None:
    pages = [
        {**ielts(name=n), "doc_type": "OTHER_CERT"} for n in ("PTE", "Pearson Test of English")
    ]
    name = next(v for v in run([tuple(pages)]).values if v.field == "english_test.name")
    assert (name.value, name.confidence) == ("pte", HIGH)
