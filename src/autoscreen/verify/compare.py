"""Compare the two readings of one page and set the confidence of each value.

Spec: docs/specs/03-cross-check.md, steps 3.1 to 3.5. Confidence comes only from agreement between
the readings and from checks, never from a model.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from autoscreen.models import (
    CheckResult,
    Confidence,
    DegreeLevel,
    DegreeReading,
    FieldValue,
    Issue,
    PageReading,
    PageType,
    PageValues,
    ReadingRoute,
    ReadValue,
    Severity,
)
from autoscreen.normalize.dates import complete_date, year_only
from autoscreen.normalize.numbers import gpa, number, scale, split_gpa
from autoscreen.normalize.text import english_test_name, fold_alefs, holds, plain, scripts, squash
from autoscreen.read.table import DEGREE_VALUES, GROUPS, PERSON
from autoscreen.reference import Reference
from autoscreen.settings import Settings
from autoscreen.verify import checks

PARTIAL = "partial_agreement"
DIFFERENT_SCRIPT = "different_script"
READING_FAILED = "one_reading_failed"
UNSURE_MATCH = "degree_match_unsure"
ID_NOT_CONFIRMED = "id_card_not_confirmed"
LOW_RESOLUTION = "low_resolution"
THIRD_DIFFERS = "third_reading_differs"
SAME_MODEL = "arabic_page_same_model"
UNMAPPED = "country_unmapped"
INCOMPLETE = "incomplete_date"
SCALE_BESIDE = "scale_beside_gpa"
CONFIRMED_BY_MRZ = "confirmed_by_mrz"

_COUNTRIES = {"nationality", "institution_country"}
# One value may hold the other: "Bachelor" and "Bachelor of Science" (step 3.4).
_CONTAINED = {"degree_title", "major", "institution"}
_NO_SCRIPT = checks.DATES | checks.BANDS | {"civil_id_number", "gpa", "gpa_scale"}


@dataclass(frozen=True)
class PageInput:
    """All that is known of one page before the comparison."""

    file_id: str
    doc_id: str
    page: int
    first: PageReading
    second: PageReading
    third: PageReading | None = None  # Arabic pages: the first reader's own image reading
    source_text: str | None = None  # what the first reading was read from, on text routes
    flags: tuple[str, ...] = ()

    @property
    def types(self) -> tuple[PageType | None, PageType | None]:
        a, b = self.first.values, self.second.values
        return a.doc_type if a else None, b.doc_type if b else None

    @property
    def doc_type(self) -> PageType:
        """The first reading's type, or the second's when the first gives none. A disagreement is
        flagged on the document."""
        return next((t for t in self.types if t not in (None, PageType.UNKNOWN)), PageType.UNKNOWN)

    def may_be(self, wanted: Collection[PageType]) -> bool:
        """The type is one of these, and the other reading does not name another kind of page."""
        return self.doc_type in wanted and all(
            t in wanted or t in (None, PageType.UNKNOWN) for t in self.types
        )

    @property
    def may_hold_ielts(self) -> bool:
        """Whether the IELTS scale applies. Other tests count to 90, 120 or 230."""
        other = (PageType.OTHER_CERT, PageType.OTHER_CERT)
        return PageType.TOEFL_REPORT not in self.types and self.types != other

    @property
    def is_id_card(self) -> bool:
        return self.may_be((PageType.NATIONAL_ID,))


@dataclass(frozen=True)
class Known:
    """What does not come from the page."""

    ref: Reference
    settings: Settings
    today: date
    civil_id: str | None = None  # from the ID card, once HIGH


@dataclass
class _Side:
    raw: ReadValue
    value: str
    flags: set[str]
    results: dict[str, bool] = field(default_factory=dict)

    @property
    def rejected(self) -> bool:
        return any(not ok and c in checks.REJECTS for c, ok in self.results.items())


@dataclass(frozen=True)
class _Pair:
    """One field in both readings. A side is None when that reading of the page failed."""

    field: str
    first: ReadValue | None
    second: ReadValue | None
    third: ReadValue | None = None
    level: DegreeLevel | None = None
    scales: tuple[str | None, str | None] = (None, None)
    results: tuple[tuple[str, bool], ...] = ()  # checks over several fields
    flags: tuple[str, ...] = ()


def printed_values(value: FieldValue, ref: Reference) -> list[str]:
    """What each reading gave, normalized, whether or not they agree."""
    return [
        normalize(value.field, side.raw, ref)[0]
        for side in (value.first, value.second)
        if side is not None and side.raw
    ]


def used_text(value: FieldValue, ref: Reference) -> str | None:
    """The printed text behind the value: the first reading that gives it."""
    if value.value is None:
        return None
    for side in (value.first, value.second):
        if (
            side is not None
            and side.raw
            and normalize(value.field, side.raw, ref)[0] == value.value
        ):
            return side.raw
    return None


def _decimal(value: Decimal) -> str:
    return f"{value.normalize():f}"


def normalize(name: str, raw: str, ref: Reference) -> tuple[str, set[str]]:
    """The value as compared and used, with flags. Falls back to the plain text."""
    text = plain(raw)
    if name in checks.DATES:
        if day := complete_date(text):
            return day, set()
        return year_only(text) or text, {INCOMPLETE}
    if name in _COUNTRIES:
        code = ref.country(raw)
        return (code, set()) if code else (fold_alefs(text), {UNMAPPED})
    found = None
    if name == "gpa":
        found = gpa(text)[0]
    elif name == "gpa_scale":
        found = scale(text)
    elif name in checks.BANDS:
        found = number(text)
    if found is not None:
        return _decimal(found), set()
    if name == "civil_id_number":
        return squash(text), set()
    if name == "english_test.name":
        return english_test_name(raw), set()
    return fold_alefs(text), set()


def _check(pair: _Pair, raw: ReadValue, own_scale: str | None, page: PageInput, known: Known,
           text: str | None) -> dict[str, bool]:  # fmt: skip
    name, printed = pair.field, raw.raw or ""
    out: dict[str, bool | None] = {}
    if name in ("holder_name_en", "holder_name_ar"):
        out[checks.SCRIPT] = checks.script_fits(name, printed)
    if name == "gpa":
        out[checks.GPA] = checks.gpa_is_number(printed, own_scale)
    if name == "gpa_scale":
        out[checks.GPA] = scale(plain(printed)) is not None
    if name == "classification":
        out[checks.CLASS] = checks.is_class(printed, known.ref)
    if name in checks.DATES:
        cfg = known.settings.checks
        out[checks.RANGE] = checks.date_in_range(name, printed, known.today, cfg)
    if name in checks.BANDS and page.may_hold_ielts:
        out[checks.RANGE] = checks.band_in_range(printed)
    if name == "civil_id_number" and not page.is_id_card and known.civil_id:
        out[checks.CIVIL_ID] = squash(plain(printed)) == known.civil_id
    fits = checks.label_fits(name, raw, known.ref)
    if text is not None and name != "degree_level":  # a category, not a printed value
        out[checks.GROUNDED] = checks.grounded(raw, text)
        fits = fits is not False and checks.label_in_text(raw, text)
    out[checks.LABEL] = fits
    return {c: ok for c, ok in out.items() if ok is not None}


def _agree(name: str, a: _Side, b: _Side) -> str | None:
    """ "" when the values agree, a flag when they do with a reservation, None when not."""
    if name not in _NO_SCRIPT:
        one, other = scripts(a.raw.raw or ""), scripts(b.raw.raw or "")
        if one and other and not one & other:
            return DIFFERENT_SCRIPT
    if squash(a.value) == squash(b.value):
        return ""
    return PARTIAL if name in _CONTAINED and holds(a.value, b.value) else None


def _needs_label(page: PageInput) -> bool:
    """Certificates list no semesters, and print the GPA inside a sentence without a label."""
    return page.types != (PageType.DEGREE_CERTIFICATE, PageType.DEGREE_CERTIFICATE)


def compare(pair: _Pair, page: PageInput, known: Known, issues: list[Issue]) -> FieldValue | None:
    """None when neither reading found the field. That is an absence only if neither failed."""
    sides: list[_Side] = []
    for n, raw in enumerate((pair.first, pair.second)):
        if raw is None or not (raw.raw or "").strip():
            continue
        text = page.source_text if n == 0 else None
        plain_value, marks = normalize(pair.field, raw.raw or "", known.ref)
        results = _check(pair, raw, pair.scales[n], page, known, text)
        sides.append(_Side(raw, plain_value, marks, results))
    if not sides:
        return None

    kept = [s for s in sides if not s.rejected]
    for side in sides:
        if side.rejected:
            why = sorted(c for c, ok in side.results.items() if not ok and c in checks.REJECTS)
            role = "first" if side.raw is pair.first else "second"
            issues.append(
                Issue(
                    applicant_id=None,  # filled in by the caller
                    stage=3,
                    code="value_rejected",
                    message=f"{', '.join(why)}: {pair.field}, {page.file_id} page {page.page}, "
                    f"{role} reading",
                    severity=Severity.INFO,
                )
            )
    # A rejected reading no longer counts, so its other checks say nothing about the value.
    merged: dict[str, bool] = dict(pair.results)
    for side in sides:
        for check, ok in side.results.items():
            if side in kept or (check in checks.REJECTS and not ok):
                merged[check] = merged.get(check, True) and ok
    if pair.field == "gpa" and kept and _needs_label(page):
        merged[checks.GPA_LABEL] = any(checks.printed_label(s.raw) for s in kept)

    flags = {*pair.flags, *(f for s in kept for f in s.flags)}
    if (pair.first is None or pair.second is None) and UNSURE_MATCH not in flags:
        flags.add(READING_FAILED)
    value: str | None = kept[0].value if kept else None
    if not kept:
        level = Confidence.LOW
    elif len(kept) == 1:
        level = Confidence.MEDIUM
    else:
        agreed = _agree(pair.field, *kept)
        level = Confidence.HIGH
        if agreed is None:
            level, value = Confidence.CONFLICT, None
        elif agreed:
            flags.add(agreed)
            if agreed == DIFFERENT_SCRIPT:
                level = Confidence.MEDIUM

    if level in (Confidence.HIGH, Confidence.MEDIUM):
        low = any(not ok for c, ok in merged.items() if c not in checks.REJECTS)
        if pair.field == "civil_id_number" and not page.is_id_card and known.civil_id is None:
            low, flags = True, {*flags, ID_NOT_CONFIRMED}
        if LOW_RESOLUTION in page.flags:
            low, flags = True, {*flags, LOW_RESOLUTION}
        if low:
            level = Confidence.LOW

    if page.first.route is ReadingRoute.ARABIC:
        if set(page.first.models) & set(page.second.models):
            flags.add(SAME_MODEL)
        if pair.third is not None and pair.third.raw and kept:
            own, _ = normalize(pair.field, pair.third.raw, known.ref)
            if _agree(pair.field, _Side(pair.third, own, set()), kept[0]) is None:
                flags.add(THIRD_DIFFERS)
                if known.settings.arabic_route.first_reader_can_veto:
                    level, value = Confidence.CONFLICT, None

    return FieldValue(
        field=pair.field,
        degree_level=pair.level,
        value=value,
        scale="%" if pair.field == "gpa" and kept and _is_percent(kept[0]) else None,
        doc_id=page.doc_id,
        page=page.page,
        first=pair.first if pair.first and pair.first.raw else None,
        second=pair.second if pair.second and pair.second.raw else None,
        third=pair.third.raw if pair.third else None,
        checks=tuple(CheckResult(check_id=c, passed=ok) for c, ok in sorted(merged.items())),
        confidence=level,
        flags=tuple(sorted(flags)),
    )


def _is_percent(side: _Side) -> bool:
    return "%" in split_gpa(plain(side.raw.raw or ""))[0]


# --- pairs of one page ------------------------------------------------------


def _filled(entries: Iterable[DegreeReading]) -> list[DegreeReading]:
    """Without entries that hold no value, and without exact repeats."""
    out: list[DegreeReading] = []
    for e in entries:
        if any(getattr(e, f).raw for f in DEGREE_VALUES) and e not in out:
            out.append(e)
    return out


def match_degrees(
    first: Iterable[DegreeReading], second: Iterable[DegreeReading]
) -> list[tuple[DegreeReading | None, DegreeReading | None, bool]]:
    """Entries with the same level. The flag is False where a match would be a guess."""
    a, b = _filled(first), _filled(second)
    out: list[tuple[DegreeReading | None, DegreeReading | None, bool]] = []
    for level in (*DegreeLevel, None):
        ones = [e for e in a if e.degree_level is level]
        others = [e for e in b if e.degree_level is level]
        unclear = level is None or len(ones) > 1 or len(others) > 1
        if not unclear and ones and others:
            out.append((ones[0], others[0], True))
        else:
            # An entry without a level may be the missing partner.
            alone = not unclear and all(e.degree_level is not None for e in (*a, *b))
            out += [(e, None, alone) for e in ones] + [(None, e, alone) for e in others]
    return out


def _scale_of(entry: DegreeReading | None) -> tuple[ReadValue | None, bool]:
    """The printed scale, or the one printed beside the GPA, as in "3.10 out of 4.00"."""
    if entry is None:
        return None, False
    if not entry.gpa_scale.raw and entry.gpa.raw:
        beside = split_gpa(plain(entry.gpa.raw))[1]
        if beside:
            return ReadValue(raw=beside, label=None), True
    return entry.gpa_scale, False


_NOTHING = ReadValue(raw=None, label=None)


def _degree_pairs(page: PageInput) -> list[_Pair]:
    a, b = page.first.values, page.second.values
    c = page.third.values if page.third else None
    out = []
    for one, other, sure in match_degrees(a.degrees if a else (), b.degrees if b else ()):
        level = (one or other).degree_level  # type: ignore[union-attr]
        own = [e for e in _filled(c.degrees if c else ()) if e.degree_level is level]
        third = own[0] if len(own) == 1 else None
        flags = () if sure else (UNSURE_MATCH,)
        # A page read by one reader only is not the same as a reader that saw no such degree.
        gap_a, gap_b = None if a is None else _NOTHING, None if b is None else _NOTHING

        def pair(name: str, x: ReadValue | None, y: ReadValue | None, *more: str,
                 level: DegreeLevel | None = level, third: DegreeReading | None = third,
                 flags: tuple[str, ...] = flags) -> _Pair:  # fmt: skip
            own = getattr(third, name) if third and name in DEGREE_VALUES else None
            return _Pair(name, x, y, own, level, flags=(*flags, *more))

        if level is not None:
            said = ReadValue(raw=level.value, label=None)
            out.append(pair("degree_level", said if one else gap_a, said if other else gap_b))
        (scale_a, beside_a), (scale_b, beside_b) = _scale_of(one), _scale_of(other)
        for name in DEGREE_VALUES:
            x = getattr(one, name) if one else gap_a
            y = getattr(other, name) if other else gap_b
            made = pair(name, x, y)
            if name == "gpa_scale":
                extra = (SCALE_BESIDE,) if beside_a or beside_b else ()
                made = pair(name, scale_a if one else gap_a, scale_b if other else gap_b, *extra)
            elif name == "gpa":
                tops = (scale_a.raw if scale_a else None, scale_b.raw if scale_b else None)
                made = _Pair(name, x, y, made.third, level, tops, flags=made.flags)
            out.append(made)
    return out


def _group_pairs(page: PageInput) -> list[_Pair]:
    a, b = page.first.values, page.second.values
    c = page.third.values if page.third else None

    def value(values: PageValues | None, group: str, name: str) -> ReadValue | None:
        if values is None:
            return None
        part = getattr(values, group)
        found: ReadValue = getattr(part, name) if part else _NOTHING
        return found

    fits = [
        checks.ielts_mean_fits(v.english_test) if v and v.english_test else None for v in (a, b)
    ]
    out = []
    for group, names in GROUPS.items():
        for name in names:
            full = f"{group}.{name}"
            results: tuple[tuple[str, bool], ...] = ()
            # One reading whose five bands add up confirms the overall band.
            if (
                full == "english_test.overall"
                and page.may_hold_ielts
                and any(f is not None for f in fits)
            ):
                results = ((checks.IELTS_MEAN, any(fits)),)
            sides = (value(a, group, name), value(b, group, name))
            third = value(c, group, name) if c else None
            out.append(_Pair(full, *sides, third, results=results))
    return out


def page_values(page: PageInput, known: Known) -> tuple[list[FieldValue], list[Issue]]:
    """Every value on one page, in a fixed order."""
    if page.first.values and page.first.route is not ReadingRoute.IMAGE and not page.source_text:
        raise ValueError("a reading from text needs that text for CHK-GROUNDED")
    a, b = page.first.values, page.second.values
    c = page.third.values if page.third else None
    pairs = [
        _Pair(
            name,
            getattr(a, name) if a else None,
            getattr(b, name) if b else None,
            getattr(c, name) if c else None,
        )
        for name in PERSON
    ]
    issues: list[Issue] = []
    out = []
    for pair in (*pairs, *_degree_pairs(page), *_group_pairs(page)):
        found = compare(pair, page, known, issues)
        if found is not None:
            out.append(found)
    return out, issues
