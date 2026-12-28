"""Stage 4: every rule of both announcements, as written in config/announcements/."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from autoscreen.announcement import Rule, Scope, load_announcement
from autoscreen.models import (
    Applicant,
    ApplicantCheck,
    ApplicantFacts,
    Classification,
    Confidence,
    DegreeFacts,
    DegreeLevel,
    DocType,
    EnglishFacts,
    FieldValue,
    Identity,
    Inventory,
    Issue,
    JobType,
    RegisterRow,
    Route,
    RuleResult,
    RuleStatus,
    Severity,
)
from autoscreen.rules.checks import CHECKS, Case
from autoscreen.rules.engine import apply, screen
from autoscreen.rules.tables import (
    GradeSystems,
    RuleTables,
    institution_key,
    load_tables,
    missing_tables,
    proposed_tables,
)
from tests.conftest import REPO_ROOT

PASS, FAIL, UNKNOWN, SKIPPED = RuleStatus
HIGH, MEDIUM, LOW, CONFLICT = Confidence
B, M, D = DegreeLevel
FOLDER = REPO_ROOT / "config" / "announcements"
ANNOUNCEMENTS = {
    r: load_announcement(r, FOLDER) for r in (Route.LECTURER_PREP, Route.INTERNAL_REPLACEMENT)
}
RULES = {r.id: r for a in ANNOUNCEMENTS.values() for r in a.rules}

# Invented tables for the invented universities. None of this belongs in config/reference/.
NORTHBAY, WEXMOOR = "northbay college", "wexmoor university"


def edition(ranking: str, year: int = 2020, **ranks: str) -> dict[str, Any]:
    """Named for ``year`` and, like QS, released in the year before."""
    names = {"north": NORTHBAY, "wex": WEXMOOR}
    listed = [{"names": [names[k]], "country": "OM", "rank": r} for k, r in ranks.items()]
    made = {"ranking": ranking, "year": year, "size": 1000, "institutions": listed}
    return {**made, "released": date(year - 1, 6, 10)}


def both(ranking: str, **ranks: str) -> list[dict[str, Any]]:
    """The editions named for and released in 2020, with the same ranks."""
    return [edition(ranking, year, **ranks) for year in (2020, 2021)]


TABLES = RuleTables.model_validate(
    {
        "exempt_countries": ["GB", "US"],
        "fields": {"physics": "PHY", "applied physics": "PHY", "law": "LAW", "chemistry": "CHE"},
        "branch_fields": ["PHY", "CHE"],
        "english_related": {"specializations": ["English Language"], "job_codes": ["ENG-9"]},
        "editions": [
            *both("QS", north="501", wex="500"),
            *both("THE", north="801-1000"),
            *both("Shanghai", north="600"),
        ],
    }
)


def fv(value: str | None, level: Confidence = HIGH, *flags: str, name: str = "x") -> FieldValue:
    return FieldValue(field=name, value=value, doc_id="d1", page=1, confidence=level, flags=flags)


def degree(level: DegreeLevel = B, **changes: Any) -> DegreeFacts:
    base: dict[str, Any] = {
        "level_evidence": fv(level.value),
        "award_evidence": fv(level.value),
        "country": fv("OM"),
        "institution": fv(WEXMOOR),
        "award_date": fv("2020-06-01"),
        "major": fv("physics"),
        "gpa_raw": fv("3.5"),
        "gpa_scale": "4",
        "gpa_4": 3.5,
    }
    return DegreeFacts(level=level, **{**base, **changes})


def gpa(printed: float, level: Confidence = HIGH) -> dict[str, Any]:
    return {"gpa_raw": fv(str(printed), level), "gpa_4": printed if level is HIGH else None}


def test_of(kind: Any = "IELTS", overall: Any = "7", taken: Any = "2025-01-01", ukvi: Any = "ukvi",
            level: Confidence = HIGH) -> EnglishFacts:  # fmt: skip
    return EnglishFacts(
        test=kind,
        overall=fv(overall, level) if overall else None,
        test_date=taken if isinstance(taken, FieldValue) or taken is None else fv(taken),
        is_ukvi=ukvi if isinstance(ukvi, FieldValue) or ukvi is None else fv(ukvi),
        doc_id="d1",
    )


test_of.__test__ = False  # type: ignore[attr-defined]


def person(*degrees: DegreeFacts, dob: Any = "1995-01-01", nation: Any = "OM",
           english: tuple[EnglishFacts, ...] = ()) -> ApplicantFacts:  # fmt: skip
    def value(v: Any) -> FieldValue | None:
        return v if v is None or isinstance(v, FieldValue) else fv(v)

    return ApplicantFacts(
        applicant_id="A",
        identity=Identity(dob=value(dob), nationality=value(nation)),
        degrees=degrees,
        english=english,
    )


def run(rule: str, facts: ApplicantFacts, tables: RuleTables = TABLES, **case: Any) -> RuleResult:
    return apply(RULES[rule], Case(facts=facts, tables=tables, **case))


# --- nationality and age ----------------------------------------------------


@pytest.mark.parametrize("rule", ["LP-NAT", "IR-NAT"])
@pytest.mark.parametrize(
    ("value", "want"),
    [
        ("OM", PASS),
        ("GB", FAIL),
        (fv("atlantis", HIGH, "country_unmapped"), UNKNOWN),
        (None, UNKNOWN),
        (fv("GB", MEDIUM), UNKNOWN),
        (fv("OM", LOW), UNKNOWN),
        (fv(None, CONFLICT), UNKNOWN),
    ],
)
def test_nationality(rule: str, value: Any, want: RuleStatus) -> None:
    assert run(rule, person(nation=value)).status is want


@pytest.mark.parametrize(
    ("rule", "born", "want"),
    [
        # At most 30 completed years on 31 August 2025: the 31st birthday decides.
        ("LP-AGE", "1995-08-30", PASS),
        ("LP-AGE", "1995-08-31", PASS),  # 30 that day
        ("LP-AGE", "1995-09-01", PASS),
        ("LP-AGE", "1994-09-01", PASS),  # 31 the day after
        ("LP-AGE", "1994-08-31", FAIL),  # 31 that day
        ("LP-AGE", "1994-08-30", FAIL),
        # Under 40 and under 50 on 28 August 2025.
        ("IR-AGE-L", "1985-08-29", PASS),
        ("IR-AGE-L", "1985-08-28", FAIL),
        ("IR-AGE-L", "1985-08-27", FAIL),
        ("IR-AGE-AP", "1975-08-29", PASS),
        ("IR-AGE-AP", "1975-08-28", FAIL),
        ("IR-AGE-AP", "1975-08-27", FAIL),
        ("LP-AGE", "1960", UNKNOWN),  # a year alone
        ("LP-AGE", None, UNKNOWN),
        ("LP-AGE", fv("1960-01-01", LOW), UNKNOWN),
        ("LP-AGE", fv(None, CONFLICT), UNKNOWN),
    ],
)
def test_age(rule: str, born: Any, want: RuleStatus) -> None:
    assert run(rule, person(dob=born)).status is want


# --- degrees and GPA --------------------------------------------------------


def test_degrees_held() -> None:
    assert run("LP-DEG", person(degree())).status is PASS
    assert run("LP-DEG", person()).status is UNKNOWN  # missing is never a failure
    transcript_only = degree(award_evidence=None)
    assert run("LP-DEG", person(transcript_only)).status is UNKNOWN
    assert run("IR-DEG-L", person(degree(), degree(M))).status is PASS
    assert run("IR-DEG-L", person(degree(M))).status is UNKNOWN
    assert run("IR-DEG-AP", person(degree(), degree(M))).status is UNKNOWN
    assert run("IR-DEG-AP", person(degree(), degree(M), degree(D))).status is PASS


@pytest.mark.parametrize(
    ("printed", "want"),
    [(2.99, FAIL), (3.0, PASS), (3.01, PASS), (None, UNKNOWN)],
)
def test_gpa_boundary(printed: float | None, want: RuleStatus) -> None:
    changes = gpa(printed) if printed else {"gpa_raw": None, "gpa_4": None}
    assert run("LP-GPA", person(degree(**changes))).status is want


def test_gpa_that_is_not_certain() -> None:
    assert run("LP-GPA", person(degree(**gpa(2.0, LOW)))).status is UNKNOWN
    assert run("LP-GPA", person(degree(**gpa(2.0, CONFLICT)))).status is UNKNOWN
    no_scale = degree(gpa_scale=None, gpa_4=None)
    got = run("LP-GPA", person(no_scale))
    assert got.status is UNKNOWN and "scale" in got.reason
    assert run("LP-GPA", person()).status is UNKNOWN


GRADES = {
    "systems": [
        {
            "id": "GB-X", "countries": ["GB"], "scale": "%", "source": "invented",
            "points": [{"result": 50, "gpa_4": 2}, {"result": 60, "gpa_4": 3},
                       {"result": 100, "gpa_4": 4}],
        },
        {
            "id": "MY-X", "countries": ["MY"], "scale": "%", "source": "invented",
            "method": "steps",
            "points": [{"result": 50, "gpa_4": 2}, {"result": 75, "gpa_4": 3}],
        },
        {
            "id": "GB-C", "countries": ["GB"], "source": "invented",
            "classes": {"First Class Honours": 3.6, "Lower Second Class": 2.0},
        },
    ],
}  # fmt: skip
PROPOSED = {"status": "PROPOSED"}
APPROVED = {"status": "APPROVED", "approved_by": "Committee", "approved_on": "2026-01-01"}


def foreign(printed: str | None, country: Any = "GB", scale: str = "%", award: Any = None) -> Any:
    return person(
        degree(
            gpa_raw=fv(printed) if printed else None,
            gpa_scale=scale if printed else None,
            gpa_4=None,
            classification=fv(award) if award else None,
            country=country if isinstance(country, FieldValue) else fv(country),
        )
    )


@pytest.mark.parametrize(
    ("facts", "want"),
    [
        (foreign("60"), PASS),
        (foreign("59.9"), FAIL),
        (foreign("72"), PASS),
        (foreign("60", scale="100"), PASS),  # "60 / 100" is a percentage
        (foreign("49"), UNKNOWN),  # below the published points
        (foreign("72", "MY"), FAIL),  # the same percentage in another country
        (foreign("75", "MY"), PASS),
        (foreign("72", "AU"), UNKNOWN),  # no system for this country
        (foreign("4.5", scale="5"), UNKNOWN),  # nor for this scale
        (foreign("72", fv("GB", MEDIUM)), UNKNOWN),
        (foreign("72", fv("atlantis", HIGH, "country_unmapped")), UNKNOWN),
        (foreign(None, award="first class honours"), PASS),
        (foreign(None, award="lower second class"), FAIL),
        (foreign(None, award="merit"), UNKNOWN),
        (foreign("55", award="first class honours"), FAIL),  # the printed number comes first
        (foreign(None), UNKNOWN),
    ],
)
def test_results_of_other_countries(facts: ApplicantFacts, want: RuleStatus) -> None:
    approved = RuleTables.model_validate({"grades": {**GRADES, **APPROVED}})
    assert run("LP-GPA", facts, approved).status is want
    # A proposed table decides nothing, and says what it would give.
    proposed = RuleTables.model_validate({"grades": {**GRADES, **PROPOSED}})
    got = run("LP-GPA", facts, proposed)
    assert got.status is UNKNOWN
    if want is not UNKNOWN:
        assert ("would meet" if want is PASS else "would not meet") in got.reason
    assert run("LP-GPA", facts, RuleTables()).status is UNKNOWN


def test_a_class_seen_by_one_reader_is_named_in_the_reason() -> None:
    facts = person(degree(gpa_raw=None, gpa_scale=None, gpa_4=None, classification=fv("x", MEDIUM)))
    got = run("LP-GPA", facts, RuleTables.model_validate({"grades": {**GRADES, **APPROVED}}))
    assert (got.status, got.confidence) == (UNKNOWN, MEDIUM)
    assert "degree class is not certain: only one reading gives it" in got.reason


def test_conversion_between_two_points() -> None:
    systems = GradeSystems.model_validate({**GRADES, **APPROVED}).systems
    assert systems[0].convert(Decimal(80)) == Decimal("3.5")  # halfway from 60 to 100
    assert systems[0].convert(Decimal(101)) is None
    assert systems[1].convert(Decimal(74)) == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "APPROVED"},  # by whom, and when?
        {**PROPOSED, "status": "DRAFT"},
        {**PROPOSED, "systems": [*GRADES["systems"], GRADES["systems"][0]]},
        {**PROPOSED, "systems": [{**GRADES["systems"][0], "source": ""}]},
        {**PROPOSED, "systems": [{**GRADES["systems"][0], "scale": None}]},
    ],
)
def test_a_wrong_conversion_table_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GradeSystems.model_validate({**GRADES, **changes})


def test_internal_gpa_covers_both_degrees() -> None:
    assert run("IR-GPA-L", person(degree(), degree(M))).status is PASS
    got = run("IR-GPA-L", person(degree(**gpa(2.9)), degree(M)))
    assert got.status is FAIL and "bachelor's" in got.reason and "master's" not in got.reason
    assert run("IR-GPA-L", person(degree())).status is UNKNOWN


# --- equivalency ------------------------------------------------------------

FOREIGN = fv("GB")


@pytest.mark.parametrize(
    ("changes", "want"),
    [
        ({}, PASS),  # from Oman
        ({"country": FOREIGN}, UNKNOWN),
        ({"country": FOREIGN, "has_equivalency": None}, UNKNOWN),
        (
            {"country": FOREIGN, "has_equivalency": True, "equivalency_evidence": fv("BACHELOR")},
            PASS,
        ),
        ({"country": None}, UNKNOWN),
        ({"country": fv("OM", MEDIUM)}, UNKNOWN),
        ({"country": fv("malaysia", HIGH, "country_unmapped")}, UNKNOWN),
        ({"country": fv(None, CONFLICT)}, UNKNOWN),
        ({"level_evidence": fv("BACHELOR", LOW)}, UNKNOWN),
    ],
)
def test_equivalency(changes: dict[str, Any], want: RuleStatus) -> None:
    assert run("LP-EQV", person(degree(**changes))).status is want


def test_accreditation_looks_at_the_highest_degree() -> None:
    abroad = degree(country=FOREIGN)
    assert run("IR-ACCRED", person(abroad, degree(M))).status is PASS
    assert run("IR-ACCRED", person(degree(), degree(M, country=FOREIGN))).status is UNKNOWN
    assert run("LP-EQV", person(degree(M))).status is UNKNOWN  # no bachelor's
    assert run("IR-ACCRED", person()).status is UNKNOWN


# --- English ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("rule", "test", "want"),
    [
        ("LP-ENG", test_of(overall="6"), FAIL),
        ("LP-ENG", test_of(overall="5.5"), FAIL),
        ("LP-ENG", test_of(overall="6.5"), PASS),
        ("LP-ENG", test_of(overall="7"), PASS),
        ("LP-ENG", test_of("TOEFL", "89", ukvi=None), FAIL),
        ("LP-ENG", test_of("TOEFL", "90", ukvi=None), PASS),
        ("LP-ENG", test_of("TOEFL", "120", ukvi=None), PASS),
        ("LP-ENG", test_of("TOEFL", "550", ukvi=None), UNKNOWN),  # the paper-based scale
        ("LP-ENG", test_of("PTE", "90"), UNKNOWN),
        ("LP-ENG", test_of(None, "62"), UNKNOWN),  # which test it is, is not clear
        ("IR-ENG-L", test_of(None, "9"), UNKNOWN),
        # UKVI: not shown, or shown by one reading only, goes to review.
        ("LP-ENG", test_of(ukvi=None), UNKNOWN),
        ("LP-ENG", test_of(ukvi=fv("ukvi", MEDIUM)), UNKNOWN),
        ("LP-ENG", test_of(overall="6", ukvi=None), FAIL),  # too low whichever test it is
        # Not older than two years on 31 August 2025.
        ("LP-ENG", test_of(taken="2023-09-01"), PASS),
        ("LP-ENG", test_of(taken="2023-08-31"), PASS),
        ("LP-ENG", test_of(taken="2023-08-30"), FAIL),
        ("LP-ENG", test_of(taken="2020"), UNKNOWN),  # a year alone
        ("LP-ENG", test_of(taken=None), UNKNOWN),
        ("LP-ENG", test_of(taken=fv("2020-01-01", MEDIUM)), UNKNOWN),
        ("LP-ENG", test_of(overall="5", level=LOW), UNKNOWN),
        ("LP-ENG", test_of(overall=None), UNKNOWN),
        ("IR-ENG-L", test_of(overall="5.5", ukvi=None), FAIL),
        ("IR-ENG-L", test_of(overall="6", ukvi=None), PASS),
        ("IR-ENG-L", test_of(overall="6", ukvi=None, taken="2023-08-30"), FAIL),
        ("IR-ENG-AP", test_of(overall="6", ukvi=None), FAIL),
        ("IR-ENG-AP", test_of(overall="6.5", ukvi=None), PASS),
        ("IR-ENG-L", test_of("TOEFL", "110"), UNKNOWN),  # no equivalent is approved
    ],
)
def test_english_test(rule: str, test: EnglishFacts, want: RuleStatus) -> None:
    assert run(rule, person(degree(), english=(test,))).status is want


EQUIVALENTS = {
    "equivalents": [
        {"id": "T1", "test": "TOEFL", "lowest": 10, "highest": 120, "taken_before": "2026-01-21",
         "scores": {"6.0": 67, "6.5": 81, "7.0": 91}, "source": "invented"},
        {"id": "T2", "test": "TOEFL", "lowest": 1, "highest": 6, "taken_from": "2026-01-21",
         "scores": {"6.0": 4, "6.5": 4.5}, "source": "invented"},
        {"id": "P", "test": "PTE", "lowest": 10, "highest": 90,
         "scores": {"6.0": 52, "6.5": 59}, "source": "invented"},
    ],
}  # fmt: skip


@pytest.mark.parametrize(
    ("rule", "test", "want"),
    [
        ("IR-ENG-L", test_of("TOEFL", "66"), FAIL),
        ("IR-ENG-L", test_of("TOEFL", "67"), PASS),
        ("IR-ENG-AP", test_of("TOEFL", "80"), FAIL),
        ("IR-ENG-AP", test_of("TOEFL", "81"), PASS),
        ("IR-ENG-L", test_of("TOEFL", "5"), UNKNOWN),  # the new scale before it existed
        ("IR-ENG-L", test_of("TOEFL", "4", "2026-02-01"), PASS),
        ("IR-ENG-L", test_of("TOEFL", "3.5", "2026-02-01"), FAIL),
        ("IR-ENG-L", test_of("TOEFL", "90", "2026-02-01"), UNKNOWN),
        ("IR-ENG-L", test_of("PTE", "51"), FAIL),
        ("IR-ENG-L", test_of("PTE", "52"), PASS),
        ("IR-ENG-L", test_of("PTE", "80", "2023-08-30"), FAIL),  # older than two years
        ("IR-ENG-L", test_of("PTE", "80", None), UNKNOWN),
        ("IR-ENG-L", test_of("PTE", "80", level=MEDIUM), UNKNOWN),
        ("IR-ENG-L", test_of("DUOLINGO", "130"), UNKNOWN),
        ("LP-ENG", test_of("PTE", "90"), UNKNOWN),  # not named by that announcement
    ],
)
def test_other_english_tests(rule: str, test: EnglishFacts, want: RuleStatus) -> None:
    facts = person(degree(), english=(test,))
    approved = RuleTables.model_validate({"equivalents": {**EQUIVALENTS, **APPROVED}})
    assert run(rule, facts, approved).status is want
    proposed = RuleTables.model_validate({"equivalents": {**EQUIVALENTS, **PROPOSED}})
    old = "more than 2 years" in run(rule, facts, approved).reason  # needs no table
    assert run(rule, facts, proposed).status is (FAIL if old else UNKNOWN)


def test_toefl_of_2026_is_not_read_on_the_old_scale() -> None:
    facts = person(degree(), english=(test_of("TOEFL", "5.5", ukvi=None),))
    assert run("LP-ENG", facts).status is UNKNOWN


@pytest.mark.parametrize(
    ("country", "awarded", "want"),
    [
        ("GB", "2023-08-31", PASS),
        ("GB", "2023-09-01", PASS),
        ("GB", "2025-08-31", PASS),
        ("GB", "2023-08-30", UNKNOWN),  # not exempt, but a test may still be handed in
        ("OM", "2024-06-01", UNKNOWN),
        (fv("GB", MEDIUM), "2024-06-01", UNKNOWN),
        ("GB", "2024", UNKNOWN),
        ("GB", "2025-09-01", UNKNOWN),  # after the announcement
    ],
)
def test_exempt_graduates_without_a_test(country: Any, awarded: str, want: RuleStatus) -> None:
    place = country if isinstance(country, FieldValue) else fv(country)
    facts = person(degree(country=place, award_date=fv(awarded)))
    assert run("LP-ENG", facts).status is want


def test_english_fails_only_when_every_way_is_closed() -> None:
    low, good, unsure = test_of(overall="5"), test_of(), test_of(ukvi=None)
    home = degree()
    assert run("LP-ENG", person(home, english=(low, good))).status is PASS
    assert run("LP-ENG", person(home, english=(low, unsure))).status is UNKNOWN
    assert run("LP-ENG", person(home, english=(low,))).status is FAIL
    # The exemption is still possible.
    maybe = degree(country=None, award_date=fv("2024-06-01"))
    assert run("LP-ENG", person(maybe, english=(low,))).status is UNKNOWN
    assert run("LP-ENG", person(english=(low,))).status is UNKNOWN
    recent = degree(country=FOREIGN, award_date=fv("2024-06-01"))
    assert run("LP-ENG", person(recent, english=(low,))).status is PASS
    # A file nobody could open may hold a better test.
    lost = {"d9": DocType.UNREADABLE}
    assert run("LP-ENG", person(home, english=(low,)), doc_types=lost).status is UNKNOWN


@pytest.mark.parametrize(
    ("band", "special", "code", "want"),
    [
        ("6.5", "English  language", None, FAIL),
        ("7", "English Language", None, PASS),
        ("6.5", "Physics", None, PASS),  # the rule does not apply
        ("6.5", "Physics", "ENG-9", FAIL),
        ("6.5", None, None, UNKNOWN),
    ],
)
def test_english_related(band: str, special: Any, code: Any, want: RuleStatus) -> None:
    facts = person(english=(test_of(overall=band, ukvi=None),))
    assert run("IR-ENG-EN", facts, specialization=special, job_code=code).status is want


def test_english_related_without_the_list() -> None:
    seven, six = (person(english=(test_of(overall=b),)) for b in ("7", "6"))
    assert run("IR-ENG-EN", six, RuleTables(), specialization="Physics").status is UNKNOWN
    assert run("IR-ENG-EN", seven, RuleTables(), specialization="Physics").status is PASS


# --- ranking and field ------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "want"),
    [
        ({}, PASS),  # QS 500 of 1000: exactly half
        ({"institution": fv(NORTHBAY)}, FAIL),  # too low in all three
        ({"institution": fv(NORTHBAY), "award_date": fv("2019-06-01")}, UNKNOWN),  # no edition
        ({"institution": fv("unlisted college")}, UNKNOWN),
        ({"award_date": fv("2020")}, PASS),  # the year is enough
        ({"award_date": None}, UNKNOWN),
        ({"institution": fv(WEXMOOR, MEDIUM)}, UNKNOWN),
        ({"country": fv("GB")}, UNKNOWN),  # another institution of the same name
        ({"country": None}, UNKNOWN),
        ({"country": fv("OM", MEDIUM)}, UNKNOWN),
        ({"institution": fv("the wexmoor university (wu)")}, PASS),
    ],
)
def test_ranking(changes: dict[str, Any], want: RuleStatus) -> None:
    assert run("IR-RANK-L", person(degree(**changes), degree(M))).status is want


def test_ranking_bands_and_gaps() -> None:
    facts = person(degree(), degree(M))
    band = RuleTables.model_validate({"editions": both("QS", wex="401-500")})
    across = RuleTables.model_validate(
        {"editions": [e for r in ("QS", "THE", "Shanghai") for e in both(r, wex="401-600")]}
    )
    one = RuleTables.model_validate({"editions": both("QS", wex="900")})
    assert run("IR-RANK-L", facts, band).status is PASS
    assert run("IR-RANK-L", facts, across).status is UNKNOWN  # the band crosses the middle
    assert run("IR-RANK-L", facts, one).status is UNKNOWN  # the other two are not known
    assert run("IR-RANK-L", facts, RuleTables()).status is UNKNOWN
    assert run("IR-RANK-AP", facts).status is UNKNOWN  # no PhD


def test_ranking_editions_named_for_and_released_in_the_year() -> None:
    facts = person(degree(), degree(M))  # awarded in 2020
    rule = RULES["IR-RANK-L"]

    def got(by: list[str], first: str, second: str) -> tuple[RuleStatus, str]:
        editions = [edition("QS", 2020, wex=first), edition("QS", 2021, wex=second)]
        tables = RuleTables.model_validate({"editions": editions})
        changed = rule.model_copy(update={"params": {**rule.params, "edition_by": by}})
        out = apply(changed, Case(facts, tables))
        return out.status, out.reason

    assert rule.params["edition_by"] == ["named"]  # decided by the project owner
    assert got(["named", "released"], "400", "450")[0] is PASS
    status, reason = got(["named", "released"], "490", "510")
    assert status is UNKNOWN and "QS 2020 rank 490 of 1000; QS 2021 rank 510 of 1000" in reason
    assert got(["named"], "490", "510")[0] is PASS
    assert got(["released"], "490", "510")[0] is UNKNOWN


def test_names_of_institutions() -> None:
    same = [
        ("The University of Tromsø", "university of tromso"),
        ("Universiti Sains Malaysia (USM)", "Universiti Sains Malaysia"),
        ("A'Sharqiyah University", "A’Sharqiyah University"),
        ("Texas A&M University", "Texas A and M University"),
        ("São Paulo", "Sao Paulo"),
        ("جامعة السلطان قابوس", "جامعة السُّلطان قابوس"),
    ]
    for a, b in same:
        assert institution_key(a) == institution_key(b), a
    assert institution_key("University of Nottingham") != institution_key(
        "University of Nottingham Malaysia"
    )


@pytest.mark.parametrize(
    ("majors", "want"),
    [
        (("physics", "in applied physics"), PASS),  # one field
        (("physics", "chemistry"), PASS),  # both taught at the branch
        (("physics", "law"), FAIL),
        (("physics", "alchemy"), UNKNOWN),
        (("physics",), UNKNOWN),
        (("physics", None), UNKNOWN),
    ],
)
def test_field(majors: tuple[Any, ...], want: RuleStatus) -> None:
    held = [
        degree(level, major=fv(m) if m else None) for level, m in zip((B, M), majors, strict=False)
    ]
    assert run("IR-FIELD", person(*held)).status is want


def test_field_without_the_branch_list() -> None:
    some = TABLES.model_copy(update={"branch_fields": None})
    facts = person(degree(), degree(M, major=fv("law")))
    assert run("IR-FIELD", facts, some).status is UNKNOWN


# --- only HIGH values decide ------------------------------------------------


def lowered(facts: ApplicantFacts, level: Confidence) -> ApplicantFacts:
    """The same facts, with every value at a lower confidence."""

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: level if k == "confidence" else walk(v) for k, v in node.items()}
        return [walk(v) for v in node] if isinstance(node, (list, tuple)) else node

    return ApplicantFacts.model_validate(walk(facts.model_dump()))


@pytest.mark.parametrize("level", [MEDIUM, LOW, CONFLICT])
@pytest.mark.parametrize("rule", [r for r in RULES if RULES[r].scope is Scope.SCREEN])
def test_lower_confidence_never_decides(rule: str, level: Confidence) -> None:
    good = person(*(degree(x) for x in (B, M, D)), english=(test_of(),))
    bad = person(
        *(degree(x, institution=fv(NORTHBAY), major=fv(m), **gpa(2.0))
          for x, m in ((B, "physics"), (M, "law"), (D, "law"))),
        dob="1950-01-01", nation="GB", english=(test_of(overall="4"),),
    )  # fmt: skip
    more = {"specialization": "English Language"}
    if rule != "IR-BRANCH":  # never decided by documents
        assert run(rule, good, **more).status is PASS
    for facts in (good, bad):
        assert run(rule, lowered(facts, level), **more).status is UNKNOWN


# --- classification ---------------------------------------------------------


def checked(facts: ApplicantFacts, job: JobType | None, *issues: Issue) -> ApplicantCheck:
    row = RegisterRow(sno=1, candidate_name="N", job_type=job)
    applicant = Applicant(
        applicant_id="A", route=Route.LECTURER_PREP, folder_name="N", register_row=row
    )
    empty = Inventory(applicant_id="A", required={})
    return ApplicantCheck(applicant=applicant, inventory=empty, facts=facts, issues=issues)


def verdict(facts: ApplicantFacts, *issues: Issue, job: Any = JobType.LECTURER_PREPARING) -> Any:
    done = checked(facts, job, *issues)
    return screen(done, ANNOUNCEMENTS[Route.LECTURER_PREP], TABLES)


GOOD = person(degree(), english=(test_of(),))


def test_eligible_lists_what_was_not_assessed() -> None:
    got = verdict(GOOD)
    assert got.classification is Classification.ELIGIBLE
    skipped = [r.rule_id for r in got.rule_results if r.status is SKIPPED]
    assert "LP-CONDUCT" in skipped and len(skipped) == 8


def test_failure_beats_unknown_and_gives_the_reason() -> None:
    got = verdict(person(degree(**gpa(2.71))))  # and no English test
    assert got.classification is Classification.INELIGIBLE
    assert got.summary_reason.startswith("INELIGIBLE: LP-GPA failed: ")
    assert "2.71" in got.summary_reason and "LP-ENG" not in got.summary_reason


def test_unknown_goes_to_review() -> None:
    got = verdict(person(degree()))
    assert got.classification is Classification.NEEDS_REVIEW and "LP-ENG" in got.summary_reason


def test_blocking_issue_comes_before_a_failure() -> None:
    issue = Issue(
        applicant_id="A", stage=3, code="name_mismatch", message="Other name.",
        severity=Severity.BLOCK,
    )  # fmt: skip
    for facts in (GOOD, person(degree(**gpa(2.0)))):
        got = verdict(facts, issue)
        assert got.classification is Classification.NEEDS_REVIEW
        assert "name_mismatch" in got.summary_reason
    warn = issue.model_copy(update={"severity": Severity.WARN})
    assert verdict(GOOD, warn).classification is Classification.ELIGIBLE


@pytest.mark.parametrize("job", [None, JobType.LECTURER])
def test_job_type_without_rules_goes_to_review(job: JobType | None) -> None:
    got = verdict(GOOD, job=job)
    assert got.classification is Classification.NEEDS_REVIEW
    assert [i.code for i in got.blocking_issues] == ["job_type_without_rules"]


def test_rules_of_the_other_job_type_are_left_out() -> None:
    announcement = ANNOUNCEMENTS[Route.INTERNAL_REPLACEMENT]
    lecturer, professor = (
        {r.rule_id for r in screen(checked(GOOD, job), announcement, TABLES).rule_results}
        for job in (JobType.LECTURER, JobType.ASSISTANT_PROFESSOR)
    )
    assert "IR-AGE-L" in lecturer and not any(r.endswith("-AP") for r in lecturer)
    assert "IR-AGE-AP" in professor and "IR-GPA-L" not in professor
    assert {"IR-FIELD", "IR-ENG-EN", "IR-ACCRED"} <= lecturer & professor


def test_an_advisory_rule_does_not_change_the_result() -> None:
    announcement = ANNOUNCEMENTS[Route.INTERNAL_REPLACEMENT]
    facts = person(degree(), degree(M), english=(test_of(),))
    got = screen(checked(facts, JobType.LECTURER), announcement, TABLES)
    assert got.classification is Classification.ELIGIBLE
    assert {r.rule_id for r in got.rule_results if r.status is UNKNOWN} == {"IR-BRANCH"}


# --- rule files and tables --------------------------------------------------


def test_every_rule_of_the_catalogue_is_in_a_file() -> None:
    text = (REPO_ROOT / "docs" / "specs" / "criteria-catalogue.md").read_text(encoding="utf-8")
    listed = {
        cell.strip().strip("`")
        for line in text.splitlines()
        if line.startswith(("| `LP-", "| `IR-"))
        for cell in line.split("|")[1].split(",")
    }
    assert listed == set(RULES)
    assert {r.check for r in RULES.values() if r.check} == set(CHECKS)


@pytest.mark.parametrize(
    "changes",
    [
        {"check": "no_such_check"},
        {"check": None},
        {"params": {"limit": 30, "comparison": "<="}},  # no reference date
        {"params": {**RULES["LP-AGE"].params, "limt": 3}},
        {"scope": "not_assessed"},
    ],
)
def test_a_wrong_rule_is_refused(changes: dict[str, Any]) -> None:
    good = RULES["LP-AGE"].model_dump()
    Rule.model_validate(good)
    with pytest.raises(ValidationError):
        Rule.model_validate({**good, **changes})


def test_tables_from_files(tmp_path: Path) -> None:
    def put(name: str, data: Any) -> None:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(yaml.safe_dump(data), encoding="utf-8")

    assert len(missing_tables(load_tables(tmp_path))) == 7
    put("english_related.yaml", {"status": "NOT_SUPPLIED", "specializations": []})
    put("rankings/PLACEHOLDER.yaml", {"status": "NOT_SUPPLIED"})
    assert len(missing_tables(load_tables(tmp_path))) == 7  # a placeholder is no table

    put("english_related.yaml", {"specializations": ["English"]})
    put("rankings/QS_2020.yaml", edition("QS", wex="1"))
    put("field_taxonomy.yaml", {"fields": {"PHY": ["Physics"]}})
    put("branch_fields.yaml", {"fields": ["PHY"]})
    put("gpa_scales.yaml", {**GRADES, **PROPOSED})
    put("english_equivalents.yaml", {**EQUIVALENTS, **APPROVED})
    put("english_exempt_countries.yaml", {"countries": [{"code": "GB", "name": "UK"}]})
    got = load_tables(tmp_path)
    assert missing_tables(got) == []
    assert proposed_tables(got) == ["gpa_scales.yaml"]
    assert got.field_of("In Physics") == "PHY"

    put("rankings/QS_2020_again.yaml", edition("QS", wex="2"))
    with pytest.raises(ValueError, match="same edition"):
        load_tables(tmp_path)
    (tmp_path / "rankings" / "QS_2020_again.yaml").unlink()
    put("rankings/QS_2021.yaml", edition("QS", 2021, wex="1001"))
    with pytest.raises(ValueError, match="not possible"):
        load_tables(tmp_path)


def test_dates_in_the_files_are_those_of_the_announcement() -> None:
    lp, ir = ANNOUNCEMENTS.values()
    assert lp.announcement_date == ir.announcement_date == date(2025, 8, 31)
    for rule in RULES.values():
        if rule.check == "english_proof":
            assert rule.params["reference_date"] == date(2025, 8, 31), rule.id
            assert rule.params["max_test_age_years"] == 2, rule.id
    assert RULES["IR-AGE-L"].params["reference_date"] == ir.application_close
