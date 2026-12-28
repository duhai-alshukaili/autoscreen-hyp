"""Stage 3 for one applicant: compare, confirm across pages, sort documents, build the facts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date

from autoscreen.announcement import Requirement
from autoscreen.classify.documents import make_documents
from autoscreen.classify.inventory import build_inventory
from autoscreen.models import (
    Applicant,
    ApplicantCheck,
    CheckResult,
    Confidence,
    DegreeLevel,
    FieldValue,
    Issue,
    PageCheck,
    PageType,
    Severity,
)
from autoscreen.reference import Reference
from autoscreen.settings import Settings
from autoscreen.verify.checks import MRZ_DIGITS, MRZ_MATCH
from autoscreen.verify.compare import (
    CONFIRMED_BY_MRZ,
    ID_NOT_CONFIRMED,
    LOW_RESOLUTION,
    Known,
    PageInput,
    page_values,
    printed_values,
)
from autoscreen.verify.facts import FactBuilder
from autoscreen.verify.mrz import Zone, read_zone

CONFIRMED_ELSEWHERE = "confirmed_elsewhere"
HIGH, LOW, CONFLICT = Confidence.HIGH, Confidence.LOW, Confidence.CONFLICT


@dataclass(frozen=True)
class _Found:
    """One value and the page it is on."""

    page: PageInput
    value: FieldValue

    def set(self, **changes: object) -> _Found:
        return replace(self, value=self.value.model_copy(update=changes))


def check_applicant(
    applicant: Applicant,
    pages: Mapping[str, Sequence[PageInput]],  # file id -> pages, of canonical files
    needs: Sequence[Requirement],
    ref: Reference,
    settings: Settings,
    today: date,
) -> ApplicantCheck:
    known = Known(ref, settings, today)
    flat = [p for f in applicant.files for p in pages.get(f.file_id, ())]
    zone, zone_seen = _zone(flat, today)

    found, issues = _values(flat, known, zone)
    card = _card_number(found)
    if card is not None:  # now the numbers on other pages can be compared with it
        found, issues = _values(flat, replace(known, civil_id=card), zone)

    levels: dict[tuple[str, int], frozenset[DegreeLevel]] = {}
    for f in found:
        if f.value.field == "degree_level" and f.value.confidence is HIGH and f.value.degree_level:
            key = (f.page.file_id, f.page.page)
            levels[key] = levels.get(key, frozenset()) | {f.value.degree_level}
    documents = make_documents(applicant.files, pages, levels, ref.slot_types)
    doc_of = {(d.file_id, n): d.doc_id for d in documents for n in d.pages}

    values = tuple(f.set(doc_id=doc_of[f.page.file_id, f.page.page]).value for f in found)
    by_doc = {(doc_of[p.file_id, p.page], p.page): p for p in flat}
    builder = FactBuilder(applicant, documents, values, by_doc, ref, settings)
    facts = builder.build()
    job = applicant.register_row.job_type if applicant.register_row else None
    inventory = build_inventory(applicant.applicant_id, job, documents, needs)

    if zone_seen and zone is None:
        issues.append(
            Issue(
                applicant_id=None,
                stage=3,
                code="mrz_ignored",
                message=f"{MRZ_DIGITS}: the machine-readable zone was not read correctly.",
                severity=Severity.INFO,
            )
        )
    mine = [i.model_copy(update={"applicant_id": applicant.applicant_id}) for i in issues]
    return ApplicantCheck(
        applicant=applicant,
        documents=documents,
        inventory=inventory,
        pages=tuple(
            PageCheck(
                file_id=p.file_id,
                doc_id=doc_of[p.file_id, p.page],
                page=p.page,
                route=p.first.route,
                first_type=p.types[0],
                second_type=p.types[1],
                flags=p.flags,
            )
            for p in flat
        ),
        values=values,
        facts=facts,
        issues=(*applicant.issues, *mine, *builder.issues, *inventory.issues),
    )


def _zone(pages: Sequence[PageInput], today: date) -> tuple[Zone | None, bool]:
    """The one valid zone on the applicant's ID card, and whether any zone was seen."""
    zones = [
        zone
        for p in pages
        if p.may_be((PageType.NATIONAL_ID,))
        for r in (p.first, p.second)
        if r.values and (zone := read_zone(r.values.mrz_lines, today.year))
    ]
    valid = {z for z in zones if z.valid}
    return (valid.pop() if len(valid) == 1 else None), bool(zones)


def _values(
    pages: Sequence[PageInput], known: Known, zone: Zone | None
) -> tuple[list[_Found], list[Issue]]:
    found: list[_Found] = []
    issues: list[Issue] = []
    for page in pages:
        got, new = page_values(page, known)
        found += [_Found(page, v) for v in got]
        issues += new
    if zone is not None:
        found = [_with_zone(f, zone, known.ref) if f.page.is_id_card else f for f in found]
    return [_confirm(f, found, known.ref) for f in found], issues


def _with_zone(f: _Found, zone: Zone, ref: Reference) -> _Found:
    """A valid zone confirms a printed value that one reading gives, or contradicts it."""
    v = f.value
    says = {
        "date_of_birth": zone.date_of_birth,
        "nationality": ref.country_of_code3(zone.nationality),
        "civil_id_number": zone.document_number,
    }.get(v.field)
    printed = printed_values(v, ref)
    if says is None or not printed:
        return f
    if says in printed:
        checks, level, value = True, HIGH, says
    elif v.field == "civil_id_number":
        return f  # the zone may hold the card's own number instead
    else:
        checks, level, value = False, CONFLICT, None
    done = {c.check_id: c for c in v.checks}
    done[MRZ_DIGITS] = CheckResult(check_id=MRZ_DIGITS, passed=True)
    done[MRZ_MATCH] = CheckResult(check_id=MRZ_MATCH, passed=checks)
    flags = {*v.flags, *([CONFIRMED_BY_MRZ] if checks else [])}
    return f.set(
        value=value,
        confidence=level,
        checks=tuple(done[c] for c in sorted(done)),
        flags=tuple(sorted(flags)),
    )


def _agreed(v: FieldValue, ref: Reference) -> bool:
    printed = printed_values(v, ref)
    return v.value is not None and printed == [v.value] * 2 and all(c.passed for c in v.checks)


def _confirm(f: _Found, found: Sequence[_Found], ref: Reference) -> _Found:
    """Raise a value from a very small picture when another document confirms it.

    Both readings must agree on both. A CV confirms nothing: it is the applicant's own claim.
    """
    v = f.value
    if v.confidence is not LOW or LOW_RESOLUTION not in v.flags or not _agreed(v, ref):
        return f
    for other in found:
        o = other.value
        if (
            (o.field, o.degree_level, o.value) == (v.field, v.degree_level, v.value)
            and other.page.file_id != f.page.file_id
            and PageType.CV not in other.page.types
            and (o.confidence is HIGH or (o.confidence is LOW and o.flags == (ID_NOT_CONFIRMED,)))
            and _agreed(o, ref)
        ):
            return f.set(confidence=HIGH, flags=tuple(sorted({*v.flags, CONFIRMED_ELSEWHERE})))
    return f


def _card_number(found: Sequence[_Found]) -> str | None:
    """The civil number on the ID card, if it is HIGH and every card agrees."""
    numbers = {
        f.value.value
        for f in found
        if f.value.field == "civil_id_number" and f.page.is_id_card and f.value.confidence is HIGH
    }
    return numbers.pop() if len(numbers) == 1 else None
