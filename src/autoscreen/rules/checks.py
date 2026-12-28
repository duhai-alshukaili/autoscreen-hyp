"""The check functions (docs/specs/04-rules.md). Pure: facts, parameters and tables in, one
outcome out. A rule in an announcement file names a check and gives its parameters.

Only a HIGH value may support PASS or FAIL. ``_sure`` is the one place that decides this.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal, NamedTuple, TypeVar

from dateutil.relativedelta import relativedelta
from pydantic import BaseModel, Field

from autoscreen.models import (
    ApplicantFacts,
    AutoScreenModel,
    Confidence,
    DegreeFacts,
    DegreeLevel,
    DocType,
    EnglishFacts,
    FieldValue,
    RuleStatus,
)
from autoscreen.rules.tables import (
    BRANCH_FIELDS,
    ENGLISH_RELATED,
    EQUIVALENTS,
    EXEMPT,
    GPA_SCALES,
    TAXONOMY,
    RuleTables,
    key,
)
from autoscreen.verify.checks import age_on

PASS, FAIL, UNKNOWN = RuleStatus.PASS, RuleStatus.FAIL, RuleStatus.UNKNOWN
OMAN = "OM"
NAMES = {
    DegreeLevel.BACHELOR: "bachelor's",
    DegreeLevel.MASTER: "master's",
    DegreeLevel.PHD: "PhD",
}


@dataclass(frozen=True)
class Case:
    """What a check may look at."""

    facts: ApplicantFacts
    tables: RuleTables = field(default_factory=RuleTables)
    doc_types: dict[str, DocType] = field(default_factory=dict)  # document id -> type
    specialization: str | None = None  # applied for, from the register
    job_code: str | None = None

    def degree(self, level: DegreeLevel) -> DegreeFacts | None:
        return next((d for d in self.facts.degrees if d.level is level), None)


class Outcome(NamedTuple):
    status: RuleStatus
    reason: str
    evidence: tuple[FieldValue, ...] = ()


P = TypeVar("P", bound=AutoScreenModel)
CHECKS: dict[str, tuple[type[AutoScreenModel], Callable[[Case, Any], Outcome]]] = {}


Checker = Callable[[Case, P], Outcome]


def check(params: type[P]) -> Callable[[Checker[P]], Checker[P]]:
    """Register a check under its function name."""

    def add(function: Checker[P]) -> Checker[P]:
        CHECKS[function.__name__] = (params, function)
        return function

    return add


# --- reading a fact ---------------------------------------------------------


def _sure(value: FieldValue | None) -> str | None:
    """The value, only when it may decide a rule."""
    if value is None or value.confidence is not Confidence.HIGH:
        return None
    return value.value


def _sure_date(value: FieldValue | None) -> date | None:
    text = _sure(value)
    return date.fromisoformat(text) if text and len(text) == 10 else None  # not a year alone


def _country(value: FieldValue | None) -> str | None:
    """The code of a country in config/reference/countries.yaml. Any other is not known here."""
    text = _sure(value)
    return text if value and text and "country_unmapped" not in value.flags else None


def _seen(*values: FieldValue | None) -> tuple[FieldValue, ...]:
    return tuple(v for v in values if v is not None)


def _not_sure(value: FieldValue | None, what: str) -> str:
    if value is None:
        return f"No {what} was found on a document that may prove it."
    if value.confidence is Confidence.HIGH:
        return f"The {what} is not complete."
    why = {
        Confidence.MEDIUM: "only one reading gives it",
        Confidence.LOW: "a check gives reason to doubt it",
        Confidence.CONFLICT: "the readings or the documents differ",
    }[value.confidence]
    return f"The {what} is not certain: {why}."


def _join(parts: list[Outcome]) -> tuple[FieldValue, ...]:
    out: list[FieldValue] = []
    for part in parts:
        out += [v for v in part.evidence if v not in out]
    return tuple(out)


def _all(parts: list[Outcome]) -> Outcome:
    """Every part must hold. The reasons of the parts that decide are given."""
    for status in (FAIL, UNKNOWN, PASS):
        deciding = [p for p in parts if p.status is status]
        if deciding:
            return Outcome(status, " ".join(p.reason for p in deciding), _join(parts))
    raise ValueError("nothing to check")


# --- person -----------------------------------------------------------------


class NoParams(AutoScreenModel):
    pass


@check(NoParams)
def nationality_omani(case: Case, _: NoParams) -> Outcome:
    value = case.facts.identity.nationality
    code = _country(value)
    if code is None:
        if _sure(value):
            return Outcome(UNKNOWN, "The nationality is not in the country table.", _seen(value))
        return Outcome(UNKNOWN, _not_sure(value, "nationality"), _seen(value))
    if code == OMAN:
        return Outcome(PASS, "The ID card shows Omani nationality.", _seen(value))
    return Outcome(FAIL, "The ID card shows another nationality.", _seen(value))


class AgeLimit(AutoScreenModel):
    limit: int = Field(ge=1)
    comparison: Literal["<", "<="]
    reference_date: date


@check(AgeLimit)
def age_limit(case: Case, p: AgeLimit) -> Outcome:
    value = case.facts.identity.dob
    born = _sure_date(value)
    if born is None:
        return Outcome(UNKNOWN, _not_sure(value, "birth date"), _seen(value))
    age = age_on(born, p.reference_date)
    meets = age < p.limit if p.comparison == "<" else age <= p.limit
    word = "under" if p.comparison == "<" else "at most"
    text = f"Aged {age} on {p.reference_date}; must be {word} {p.limit}."
    return Outcome(PASS if meets else FAIL, text, _seen(value))


# --- degrees ----------------------------------------------------------------


class DegreesHeld(AutoScreenModel):
    levels: tuple[DegreeLevel, ...] = Field(min_length=1)


@check(DegreesHeld)
def degrees_held(case: Case, p: DegreesHeld) -> Outcome:
    return _all([_held(case, level) for level in p.levels])


def _held(case: Case, level: DegreeLevel) -> Outcome:
    name, degree = NAMES[level], case.degree(level)
    if degree is None:
        return Outcome(UNKNOWN, f"No document shows a {name} degree.")
    if _sure(degree.award_evidence):
        return Outcome(PASS, f"A document proves the {name} degree.", _seen(degree.award_evidence))
    text = f"No certificate, graduation letter or decision clearly proves the {name} degree."
    return Outcome(UNKNOWN, text, _seen(degree.level_evidence))


class MinGpa(AutoScreenModel):
    minimum: Decimal = Field(gt=0, le=4)
    gpa_applies_to: tuple[DegreeLevel, ...] = Field(min_length=1)


@check(MinGpa)
def min_gpa(case: Case, p: MinGpa) -> Outcome:
    return _all([_gpa(case, p.minimum, level) for level in p.gpa_applies_to])


def _gpa(case: Case, minimum: Decimal, level: DegreeLevel) -> Outcome:
    name, degree = NAMES[level], case.degree(level)
    if degree is None:
        return Outcome(UNKNOWN, f"No document shows a {name} degree.")
    value = degree.gpa_raw
    printed = _sure(value)
    if degree.gpa_4 is not None and printed is not None:
        result = Decimal(str(degree.gpa_4))
        text = f"The {name} GPA is {result:.2f} out of 4; at least {minimum:.2f} is needed."
        return Outcome(PASS if result >= minimum else FAIL, text, _seen(value))
    if value is not None and printed is None:  # an unsure GPA is not replaced by a class
        return Outcome(UNKNOWN, _not_sure(value, f"{name} GPA"), _seen(value))
    if printed is not None and degree.gpa_scale is None:
        text = f"The {name} GPA is {printed}, but its scale is not certain."
        return Outcome(UNKNOWN, text, _seen(value))
    return _converted(case, minimum, degree, printed)


def _converted(case: Case, minimum: Decimal, degree: DegreeFacts, printed: str | None) -> Outcome:
    """A result on another scale, or a degree class, through the table for its country."""
    name, grades = NAMES[degree.level], case.tables.grades
    award = _sure(degree.classification)
    if printed is None and award is None:
        if degree.classification is not None:
            text = _not_sure(degree.classification, f"{name} degree class")
            return Outcome(UNKNOWN, f"No GPA was found. {text}", _seen(degree.classification))
        return Outcome(UNKNOWN, _not_sure(degree.gpa_raw, f"{name} GPA"))
    if printed is not None:
        used, scale = degree.gpa_raw, degree.gpa_scale
        shown = f"{printed}%" if scale == "%" else f"{printed} out of {scale}"
    else:
        used, scale, shown = degree.classification, None, f"'{award}'"
    evidence = _seen(used, degree.country)
    if grades is None:
        text = f"The {name} result is {shown}, and {GPA_SCALES} is not supplied."
        return Outcome(UNKNOWN, text, evidence)
    country = _country(degree.country)
    if country is None:
        text = f"The {name} result is {shown}, but its country is not certain."
        return Outcome(UNKNOWN, text, evidence)
    system, result = grades.find(country, scale), None
    if system is not None:
        result = (
            system.convert(Decimal(printed))
            if printed is not None
            else next((g for c, g in system.classes.items() if key(c) == key(award or "")), None)
        )
    if system is None or result is None:
        text = f"The {name} result is {shown}. {GPA_SCALES} has no conversion for it ({country})."
        return Outcome(UNKNOWN, text, evidence)
    meets = result >= minimum
    text = f"The {name} result {shown} converts to {result:.2f} out of 4 by table {system.id}"
    if not grades.approved:
        would = "meet" if meets else "not meet"
        text += f". It would {would} {minimum:.2f}, but the table is proposed, not approved."
        return Outcome(UNKNOWN, text, evidence)
    return Outcome(PASS if meets else FAIL, f"{text}; at least {minimum:.2f} is needed.", evidence)


class Equivalency(AutoScreenModel):
    degree: Literal["BACHELOR", "HIGHEST"]


@check(Equivalency)
def equivalency_present(case: Case, p: Equivalency) -> Outcome:
    """Never FAIL: a missing document does not prove that there is no decision."""
    if p.degree == "HIGHEST":
        order = list(DegreeLevel)
        degree = max(case.facts.degrees, key=lambda d: order.index(d.level), default=None)
    else:
        degree = case.degree(DegreeLevel.BACHELOR)
    if degree is None:
        return Outcome(UNKNOWN, "No degree was found, so its country is not known.")
    name = NAMES[degree.level]
    if _sure(degree.level_evidence) is None:
        text = f"It is not certain that there is a {name} degree."
        return Outcome(UNKNOWN, text, _seen(degree.level_evidence))
    if _sure(degree.equivalency_evidence):
        text = f"A Ministry equivalency decision for the {name} degree was found."
        return Outcome(PASS, text, _seen(degree.equivalency_evidence))
    if _country(degree.country) == OMAN:
        text = f"The {name} degree is from Oman, so no decision is needed."
        return Outcome(PASS, text, _seen(degree.country))
    where = "is from outside Oman" if _country(degree.country) else "may be from outside Oman"
    if degree.has_equivalency is None:
        text = f"The {name} degree {where}, and it is not certain which page is the decision."
    else:
        text = f"The {name} degree {where}, and no equivalency decision for it was found."
    return Outcome(UNKNOWN, text, _seen(degree.country, degree.equivalency_evidence))


class Ranking(AutoScreenModel):
    levels: tuple[DegreeLevel, ...] = Field(min_length=1)
    rankings: tuple[str, ...] = Field(min_length=1)
    top_share: Decimal = Field(gt=0, le=1)
    # Which edition is "in the year of graduation": the one named for that year, or the one
    # released in it (QS 2020 came out in 2019). With both, they must agree.
    edition_by: tuple[Literal["named", "released"], ...] = Field(min_length=1)
    country_must_match: bool = True  # institutions in different countries share names


@check(Ranking)
def institution_ranked(case: Case, p: Ranking) -> Outcome:
    return _all([_ranked(case, p, level) for level in p.levels])


def _ranked(case: Case, p: Ranking, level: DegreeLevel) -> Outcome:
    """Any one ranking is enough. FAIL only when every ranking clearly places it too low."""
    name, degree = NAMES[level], case.degree(level)
    if degree is None:
        return Outcome(UNKNOWN, f"No document shows a {name} degree.")
    evidence = _seen(degree.institution, degree.award_date)
    institution, awarded = _sure(degree.institution), _sure(degree.award_date)
    if institution is None:
        return Outcome(UNKNOWN, _not_sure(degree.institution, f"{name} institution"), evidence)
    if awarded is None:
        return Outcome(UNKNOWN, _not_sure(degree.award_date, f"{name} award date"), evidence)
    country = _country(degree.country)
    if p.country_must_match:
        evidence = _seen(degree.institution, degree.country, degree.award_date)
    year, below, notes = int(awarded[:4]), [], []
    for ranking in p.rankings:
        views = [_view(case, p, ranking, by, year, institution, country) for by in p.edition_by]
        notes += [v.text for v in views if v.text not in notes]
        text = "; ".join(dict.fromkeys(v.text for v in views))
        if all(v.inside for v in views):
            return Outcome(PASS, f"The {name} institution: {text}.", evidence)
        if all(v.inside is False for v in views):
            below.append(text)
    if len(below) == len(p.rankings):
        text = f"The {name} institution: {'; '.join(below)}. None is within the limit."
        return Outcome(FAIL, text, evidence)
    return Outcome(UNKNOWN, f"The {name} institution: {'; '.join(notes)}.", evidence)


class _View(NamedTuple):
    inside: bool | None  # None: this edition does not settle it
    text: str


def _view(case: Case, p: Ranking, ranking: str, by: str, year: int, institution: str,
          country: str | None) -> _View:  # fmt: skip
    edition = next(
        (
            e
            for e in case.tables.editions
            if e.ranking == ranking
            and (e.year if by == "named" else e.released.year if e.released else None) == year
        ),
        None,
    )
    if edition is None:
        return _View(None, f"no {ranking} edition {by} {year}")
    title, listed = f"{ranking} {edition.year}", edition.named(institution)
    if not listed:
        return _View(None, f"{title} does not list this name")
    if p.country_must_match:
        if country is None:
            return _View(None, f"{title} lists this name, but the country is not certain")
        listed = [i for i in listed if i.country == country]
        if not listed:
            return _View(None, f"{title} lists this name in another country only")
    if len({i.span for i in listed}) > 1:
        return _View(None, f"{title} lists this name twice")
    best, worst = listed[0].span
    limit = p.top_share * edition.size
    text = f"{title} rank {listed[0].rank} of {edition.size}"
    inside = True if worst <= limit else False if best > limit else None
    return _View(inside, text if inside is not None else f"{text}, a band across the limit")


@check(NoParams)
def same_field(case: Case, _: NoParams) -> Outcome:
    degrees = case.facts.degrees
    majors = _seen(*(d.major for d in degrees))
    if len(degrees) < 2:
        return Outcome(UNKNOWN, "Fewer than two degrees were found to compare.", majors)
    codes: list[str] = []
    for d in degrees:
        major = _sure(d.major) if _sure(d.level_evidence) else None
        if major is None:
            return Outcome(UNKNOWN, _not_sure(d.major, f"{NAMES[d.level]} major"), majors)
        code = case.tables.field_of(major)
        if code is None:
            text = f"{TAXONOMY} has no field for the {NAMES[d.level]} major '{major}'."
            return Outcome(UNKNOWN, text, majors)
        codes.append(code)
    if len(set(codes)) == 1:
        return Outcome(PASS, f"All degrees are in one field ({codes[0]}).", majors)
    listed = ", ".join(sorted(set(codes)))
    taught = case.tables.branch_fields
    if taught is None:
        text = f"The degrees are in different fields ({listed}), and {BRANCH_FIELDS} is missing."
        return Outcome(UNKNOWN, text, majors)
    if set(codes) <= taught:
        return Outcome(PASS, f"The branch teaches all the fields ({listed}).", majors)
    text = f"The degrees are in different fields ({listed}), and the branch does not teach all."
    return Outcome(FAIL, text, majors)


@check(NoParams)
def same_branch(case: Case, _: NoParams) -> Outcome:
    """A CV is the applicant's own claim, so it is shown but settles nothing."""
    value = case.facts.employment.branch
    return Outcome(
        UNKNOWN, "Only a list from Human Resources can confirm the branch.", _seen(value)
    )


# --- English ----------------------------------------------------------------


class TestLimit(AutoScreenModel):
    __test__ = False  # not a pytest class

    minimum: Decimal
    # Outside these limits the score is on another scale: the paper-based TOEFL goes to 677, and
    # the TOEFL of 2026 from 1 to 6.
    lowest: Decimal = Decimal(0)
    highest: Decimal
    ukvi: bool = False


class GraduateExemption(AutoScreenModel):
    years: int = Field(ge=1)


class EnglishProof(AutoScreenModel):
    reference_date: date
    tests: dict[str, TestLimit] = Field(min_length=1)  # IELTS, TOEFL; others are not approved
    max_test_age_years: int | None = None
    exempt_graduates: GraduateExemption | None = None
    only_if_english_related: bool = False
    accept_equivalents: bool = False  # other tests, through english_equivalents.yaml


@check(EnglishProof)
def english_proof(case: Case, p: EnglishProof) -> Outcome:
    """One way is enough. FAIL only when every way is clearly closed."""
    ways = [_test(case, e, p) for e in case.facts.english]
    best = next((w for w in ways if w.status is PASS), None)
    if p.only_if_english_related and best is None:
        related = case.tables.english_related
        if related is None:
            text = f"{ENGLISH_RELATED} is missing, so it is not known whether the rule applies."
            return Outcome(UNKNOWN, text, _join(ways))
        if not case.specialization:
            return Outcome(UNKNOWN, "The register gives no specialization.", _join(ways))
        if not related.holds(case.specialization, case.job_code):
            return Outcome(PASS, "The specialization applied for is not related to English.")
    exempt = _exempt(case, p) if p.exempt_graduates and best is None else None
    if best or (exempt and exempt.status is PASS):
        return best or exempt  # type: ignore[return-value]
    parts = [*ways, *([exempt] if exempt else [])]
    if not ways:
        text = "No accepted English test was found."
        return Outcome(UNKNOWN, f"{text} {exempt.reason}" if exempt else text, _join(parts))
    unread = [d for d, kind in case.doc_types.items() if kind is DocType.UNREADABLE]
    if all(w.status is FAIL for w in parts) and not unread:
        return Outcome(FAIL, " ".join(w.reason for w in parts), _join(parts))
    open_ways = [w.reason for w in parts if w.status is UNKNOWN]
    if not open_ways:
        open_ways = [*(w.reason for w in ways), "A file that cannot be read may hold another test."]
    return Outcome(UNKNOWN, " ".join(open_ways), _join(parts))


def _test(case: Case, test: EnglishFacts, p: EnglishProof) -> Outcome:
    evidence = _seen(test.overall, test.test_date, test.is_ukvi)
    if test.test is None:
        text = "An English test was found, but the readings do not show which test it is."
        return Outcome(UNKNOWN, text, evidence)
    name, limit = test.test, p.tests.get(test.test)
    score, taken = _sure(test.overall), _sure_date(test.test_date)
    oldest = p.reference_date - relativedelta(years=p.max_test_age_years or 0)
    old = bool(p.max_test_age_years and taken and taken < oldest)
    too_old = (
        f"The {name} test was taken on {taken}, more than {p.max_test_age_years} years before "
        f"{p.reference_date}."
    )
    if limit is None:
        if not p.accept_equivalents:
            text = f"The announcement does not name {name} as proof of English."
            return Outcome(UNKNOWN, text, evidence)
        if old:
            return Outcome(FAIL, too_old, evidence)
        return _equivalent(case, name, test, p, score, taken, evidence)
    if score is not None and not limit.lowest <= Decimal(score) <= limit.highest:
        text = f"{name} {score} is not between {limit.lowest} and {limit.highest}: another scale."
        return Outcome(UNKNOWN, text, evidence)
    if score is not None and Decimal(score) < limit.minimum:
        return Outcome(FAIL, f"{name} {score} is below {limit.minimum}.", evidence)
    if old:
        return Outcome(FAIL, too_old, evidence)
    if score is None:
        return Outcome(UNKNOWN, _not_sure(test.overall, f"{name} score"), evidence)
    if p.max_test_age_years and taken is None:
        return Outcome(UNKNOWN, _not_sure(test.test_date, f"{name} test date"), evidence)
    if limit.ukvi and _sure(test.is_ukvi) is None:
        text = f"{name} {score} meets the score, but not both readings show that it is UKVI."
        return Outcome(UNKNOWN, text, evidence)
    kind = f"{name} for UKVI" if limit.ukvi else name
    when = f", taken on {taken}" if taken else ""
    return Outcome(PASS, f"{kind} {score}{when}; at least {limit.minimum} is needed.", evidence)


def _equivalent(
    case: Case,
    name: str,
    test: EnglishFacts,
    p: EnglishProof,
    score: str | None,
    taken: date | None,
    evidence: tuple[FieldValue, ...],
) -> Outcome:
    """Another test in place of IELTS. The date decides which version of its scale applies."""
    table, wanted = case.tables.equivalents, p.tests["IELTS"].minimum
    if table is None:
        return Outcome(UNKNOWN, f"{name}: {EQUIVALENTS} is not supplied.", evidence)
    if score is None:
        return Outcome(UNKNOWN, _not_sure(test.overall, f"{name} score"), evidence)
    if taken is None:
        return Outcome(UNKNOWN, _not_sure(test.test_date, f"{name} test date"), evidence)
    row = table.find(name, taken)
    scores = row.scores if row else {}
    needed = next((s for band, s in scores.items() if Decimal(band) == wanted), None)
    if row is None or needed is None or not row.lowest <= Decimal(score) <= row.highest:
        text = f"{EQUIVALENTS} does not cover {name} {score}, taken on {taken}, for IELTS {wanted}."
        return Outcome(UNKNOWN, text, evidence)
    meets = Decimal(score) >= needed
    text = f"{name} {score}, taken on {taken}; IELTS {wanted} equals {needed} by table {row.id}"
    if not table.approved:
        would = "meet" if meets else "not meet"
        text += f". It would {would} the limit, but the table is proposed, not approved."
        return Outcome(UNKNOWN, text, evidence)
    return Outcome(PASS if meets else FAIL, f"{text}.", evidence)


def _exempt(case: Case, p: EnglishProof) -> Outcome:
    """Recent graduates of the countries in the announcement. FAIL here means "not exempt"."""
    assert p.exempt_graduates is not None
    degree = case.degree(DegreeLevel.BACHELOR)
    countries = case.tables.exempt_countries
    if countries is None:
        return Outcome(UNKNOWN, f"{EXEMPT} is missing, so the exemption cannot be checked.")
    if degree is None or _sure(degree.level_evidence) is None:
        return Outcome(UNKNOWN, "No bachelor's degree is certain, so an exemption is possible.")
    evidence = _seen(degree.country, degree.award_date)
    country, awarded = _country(degree.country), _sure_date(degree.award_date)
    years = p.exempt_graduates.years
    if country and country not in countries:
        return Outcome(FAIL, "The bachelor's degree is not from an exempt country.", evidence)
    if awarded and awarded < p.reference_date - relativedelta(years=years):
        text = f"The bachelor's degree is from {awarded}, too early for the exemption."
        return Outcome(FAIL, text, evidence)
    if country and awarded and awarded <= p.reference_date:
        text = f"Exempt: bachelor's degree from an English-speaking country, awarded on {awarded}."
        return Outcome(PASS, text, evidence)
    return Outcome(UNKNOWN, "It is not certain whether the exemption applies.", evidence)


def read_params(name: str, params: dict[str, Any]) -> BaseModel:
    """Validated parameters. An unknown check or parameter is an error."""
    if name not in CHECKS:
        raise ValueError(f"unknown check '{name}'")
    return CHECKS[name][0].model_validate(params)
