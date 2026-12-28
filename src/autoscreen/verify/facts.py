"""Build one ApplicantFacts from the checked values (docs/specs/03-cross-check.md, step 3.7).

A fact comes only from a page that may supply it (config/reference/field_sources.yaml). Any page
can raise a conflict. Nothing is averaged and no conflict is settled here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from autoscreen.classify.documents import DUPLICATE, TYPE_UNCONFIRMED
from autoscreen.ingest.names import name_key
from autoscreen.models import (
    Applicant,
    ApplicantFacts,
    CheckResult,
    Confidence,
    Conflict,
    DegreeFacts,
    DegreeLevel,
    DocType,
    Document,
    EmploymentFacts,
    EnglishFacts,
    FieldValue,
    Identity,
    Issue,
    PageType,
    ReadValue,
    RegisterChecks,
    Severity,
)
from autoscreen.normalize.numbers import number
from autoscreen.normalize.text import holds, names_ukvi, plain, scripts, squash
from autoscreen.reference import Reference
from autoscreen.settings import Settings
from autoscreen.verify.checks import CROSS_DOC, DATES
from autoscreen.verify.compare import (
    CONFIRMED_BY_MRZ,
    LOW_RESOLUTION,
    READING_FAILED,
    PageInput,
    printed_values,
)

SCALE_ASSUMED = "scale_assumed"
NAME_OF_TEST = "english_test.name"
HIGH = Confidence.HIGH

# Facts that two documents must agree on. Titles and classes are worded differently on a
# certificate, a transcript and an equivalency decision, so a difference there says nothing.
_CROSS_CHECKED = {
    *("civil_id_number", "date_of_birth", "nationality"),
    *("major", "institution", "institution_country", "award_date", "gpa"),
}
_CONTAINED = {"major", "institution"}


@dataclass
class FactBuilder:
    applicant: Applicant
    documents: Sequence[Document]
    values: Sequence[FieldValue]  # in document and page order
    pages: Mapping[tuple[str, int], PageInput]  # (document, page)
    ref: Reference
    settings: Settings
    conflicts: list[Conflict] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    # --- choosing -----------------------------------------------------------

    def usable(
        self, name: str, sources: Sequence[PageType], level: DegreeLevel | None = None
    ) -> list[tuple[int, FieldValue]]:
        """Values from pages that may supply the fact, best source first."""
        found = []
        for v in self.values:
            page = self.pages[v.doc_id, v.page]
            if v.field == name and v.degree_level is level and page.may_be(sources):
                found.append((sources.index(page.doc_type), v))
        return sorted(found, key=lambda t: t[0])

    def differs(self, a: FieldValue, b: FieldValue) -> bool:
        """Whether two HIGH values contradict each other. In doubt about form, they do not."""
        if a.value is None or b.value is None or a.scale != b.scale:
            return False
        x, y = a.value, b.value
        if a.field in DATES and 4 in (len(x), len(y)):  # one of them is a year alone
            return x[:4] != y[:4]
        one, other = scripts(x), scripts(y)
        if one and other and not one & other:
            return False
        if a.field in _CONTAINED and holds(x, y):
            return False
        return squash(x) != squash(y)

    def _against(self, best: FieldValue, other: FieldValue) -> bool:
        """An uncertain value contradicts a fact when none of its readings gives that fact.

        Against a value that the check digits confirm, both readings must also give the same one:
        readers copy pieces of the machine-readable lines on the back of the card.
        """
        read = printed_values(other, self.ref)
        if CONFIRMED_BY_MRZ in best.flags and not (len(read) == 2 and read[0] == read[1]):
            return False
        return bool(read) and all(
            self.differs(best, other.model_copy(update={"value": r})) for r in read
        )

    def choose(
        self,
        name: str,
        sources: Sequence[PageType],
        level: DegreeLevel | None = None,
        only: Callable[[FieldValue], bool] | None = None,
    ) -> FieldValue | None:
        """``only`` keeps the values it accepts, when there are any."""
        found = self.usable(name, sources, level)
        if only is not None:
            found = [(r, v) for r, v in found if only(v)] or found
        if not found:
            return None
        rank, best = next(
            ((r, v) for r, v in found if v.confidence is HIGH),
            next(((r, v) for r, v in found if v.value is not None), found[0]),
        )
        if name not in _CROSS_CHECKED or best.value is None:
            return best
        same = [v for v in self.values if v.field == name and v.degree_level is level]
        others = [v for v in same if v is not best and v.confidence is HIGH]
        clash = [v for v in others if self.differs(best, v)]
        clash += [
            v
            for r, v in found
            if r <= rank
            and v is not best
            and v.confidence in (Confidence.MEDIUM, Confidence.CONFLICT)
            and self._against(best, v)
        ]
        if clash:
            self.conflicts.append(
                Conflict(field=name, values=(best, *clash), note=f"{CROSS_DOC}: documents differ")
            )
            where = ", ".join(dict.fromkeys(f"{v.doc_id} page {v.page}" for v in (best, *clash)))
            self._issue(
                "document_conflict", Severity.WARN, f"{CROSS_DOC}: {name} differs ({where})"
            )
            return self._checked(best, False).model_copy(
                update={"confidence": Confidence.CONFLICT, "value": None}
            )
        confirmed = any(v.doc_id != best.doc_id and v.value == best.value for v in others)
        return self._checked(best, True) if confirmed else best

    @staticmethod
    def _checked(value: FieldValue, passed: bool) -> FieldValue:
        done = (*value.checks, CheckResult(check_id=CROSS_DOC, passed=passed))
        return value.model_copy(update={"checks": tuple(sorted(done, key=lambda c: c.check_id))})

    def _issue(self, code: str, severity: Severity, message: str) -> None:
        self.issues.append(
            Issue(
                applicant_id=self.applicant.applicant_id,
                stage=3,
                code=code,
                message=message,
                severity=severity,
            )
        )

    # --- the record ---------------------------------------------------------

    def build(self) -> ApplicantFacts:
        person = self.ref.sources.person
        names = tuple(
            v
            for f in ("holder_name_en", "holder_name_ar")
            for _, v in self.usable(f, (PageType.NATIONAL_ID,))
        )
        civil = self.choose("civil_id_number", person["civil_id_number"])
        identity = Identity(
            names=names,
            civil_id=civil,
            dob=self.choose("date_of_birth", person["date_of_birth"]),
            nationality=self.choose("nationality", person["nationality"]),
        )
        english = self._english()
        self._names_match(names)
        return ApplicantFacts(
            applicant_id=self.applicant.applicant_id,
            identity=identity,
            degrees=tuple(d for level in DegreeLevel if (d := self._degree(level))),
            english=english,
            employment=EmploymentFacts(
                **{
                    f: self.choose(f"employment.{f}", self.ref.sources.employment)
                    for f in EmploymentFacts.model_fields
                }
            ),
            register_checks=self._register(civil, english),
            conflicts=tuple(self.conflicts),
        )

    def _degree(self, level: DegreeLevel) -> DegreeFacts | None:
        sources = self.ref.sources

        def fact(name: str) -> FieldValue | None:
            return self.choose(name, sources.for_degree(name), level)

        evidence = fact("degree_level")
        if evidence is None:
            return None
        # A GPA printed out of 4 is used before a percentage, also when it is less certain: the
        # university's own conversion must not be replaced by ours.
        mark = self.choose(
            "gpa",
            sources.for_degree("gpa"),
            level,
            only=lambda v: v.value is not None and v.scale is None and self._scale(v, level) == "4",
        )
        top = self._scale(mark, level)
        gpa_4 = None
        if mark and mark.confidence is HIGH and mark.value and mark.scale is None:
            if top == "4":
                gpa_4 = float(mark.value)
            elif self._may_assume_4(mark, level):
                gpa_4 = float(mark.value)
                mark = mark.model_copy(
                    update={"flags": tuple(sorted({*mark.flags, SCALE_ASSUMED}))}
                )
        docs = {
            v.doc_id
            for _, v in self.usable("degree_level", sources.for_degree("degree_level"), level)
        }
        return DegreeFacts(
            level=level,
            level_evidence=evidence,
            award_evidence=next(
                (
                    v
                    for _, v in self.usable("degree_level", sources.award, level)
                    if v.confidence is HIGH
                ),
                None,
            ),
            title=fact("degree_title"),
            major=fact("major"),
            institution=fact("institution"),
            country=fact("institution_country"),
            award_date=fact("award_date"),
            classification=fact("classification"),
            gpa_raw=mark,
            gpa_scale="%" if mark and mark.scale else top,
            gpa_4=gpa_4,
            has_equivalency=(decided := self._equivalency(level))[0],
            equivalency_evidence=decided[1],
            supporting_docs=tuple(d.doc_id for d in self.documents if d.doc_id in docs),
        )

    def _scale(self, mark: FieldValue | None, level: DegreeLevel) -> str | None:
        """The HIGH scale on the page of the GPA itself. A scale on another page is no proof."""
        if mark is None:
            return None
        for v in self.values:
            here = (v.doc_id, v.page) == (mark.doc_id, mark.page)
            if here and v.field == "gpa_scale" and v.degree_level is level and v.confidence is HIGH:
                return v.value
        return None

    def _may_assume_4(self, mark: FieldValue, level: DegreeLevel) -> bool:
        """Only with the committee's switch, and only when both readings found no scale at all."""
        seen = any(v.field == "gpa_scale" and v.degree_level is level for v in self.values)
        return (
            self.settings.checks.assume_gpa_scale_4
            and not seen
            and READING_FAILED not in mark.flags
            and float(mark.value or "nan") <= 4
        )

    def _equivalency(self, level: DegreeLevel) -> tuple[bool | None, FieldValue | None]:
        """Whether a decision for this level was found, and the level printed on it."""
        found = [d for d in self.documents if d.doc_type is DocType.EQUIVALENCY]
        sure = {
            d.doc_id for d in found if d.degree_level is level and TYPE_UNCONFIRMED not in d.flags
        }
        for v in self.values:
            here = v.doc_id in sure and v.field == "degree_level" and v.degree_level is level
            if here and v.confidence is HIGH:
                return True, v
        unsure = any(d.degree_level in (None, level) for d in found)
        maybe = any(PageType.EQUIVALENCY in p.types for p in self.pages.values())
        return (None if unsure or (maybe and not found) else False), None

    def _english(self) -> tuple[EnglishFacts, ...]:
        kinds = (*self.ref.sources.english_test, PageType.OTHER_CERT)
        out = []
        for doc in self.documents:
            if DUPLICATE in doc.flags:
                continue
            test, is_test = self._which_test(doc)
            if not is_test:
                continue
            own: dict[str, FieldValue] = {}
            for v in self.values:
                if v.doc_id == doc.doc_id and self.pages[v.doc_id, v.page].may_be(kinds):
                    group, _, name = v.field.partition(".")
                    if group == "english_test":
                        own.setdefault(name, v)
            out.append(
                EnglishFacts(
                    test=test,
                    **{f: own.get(f) for f in ("overall", "test_date", "module")},
                    is_ukvi=_ukvi([own.get(f) for f in ("is_ukvi", "name", "module")]),
                    sections={
                        s: own[s]
                        for s in ("listening", "reading", "speaking", "writing")
                        if s in own
                    },
                    doc_id=doc.doc_id,
                )
            )
        return tuple(out)

    def _which_test(self, doc: Document) -> tuple[str | None, bool]:
        """The test that both readings show, and whether the document may be a test at all.

        The printed name counts, not the page type: readers call a PTE report a TOEFL report, and
        its score would then be judged on the wrong scale. The type is used only by a reading that
        gives no name.
        """
        tests = {t.value: t.value.split("_")[0] for t in self.ref.sources.english_test}
        if doc.doc_type.value not in (*tests, DocType.OTHER_CERT.value, DocType.UNKNOWN.value):
            return None, False
        names = [v for v in self.values if v.doc_id == doc.doc_id and v.field == NAME_OF_TEST]
        pages = [p for (doc_id, _), p in self.pages.items() if doc_id == doc.doc_id]
        shown: list[set[str | None]] = []
        for side in (0, 1):
            read = [(v.first, v.second)[side] for v in names]
            printed = [r.raw for r in read if r is not None and r.raw]
            types = [t for p in pages if (t := p.types[side]) is not None]
            by_type = {tests[t.value] for t in types if t.value in tests}
            shown.append({self.ref.english_test(n) for n in printed} if printed else {*by_type})
        first, second = shown
        both = first == second and len(first) == 1
        return (
            next(iter(first)) if both else None,
            doc.doc_type.value in tests or bool((first | second) - {None}),
        )

    def _register(
        self, civil: FieldValue | None, english: Sequence[EnglishFacts]
    ) -> RegisterChecks:
        row = self.applicant.register_row
        if row is None:
            return RegisterChecks()

        def same(
            said: str | None, read: FieldValue | None, form: Callable[[str], object]
        ) -> bool | None:
            if not said or read is None or read.confidence is not HIGH or not read.value:
                return None
            return form(said) == form(read.value)

        scores = [
            agrees
            for e in english
            if (agrees := same(row.english_self_reported, e.overall, lambda t: number(plain(t))))
            is not None
        ]
        return RegisterChecks(
            english_agrees=any(scores) if scores else None,
            civil_id_agrees=same(row.register_id, civil, lambda t: squash(plain(t))),
        )

    def _names_match(self, card: Sequence[FieldValue]) -> None:
        """A document in another person's name blocks the applicant."""
        row = self.applicant.register_row
        for name in ("holder_name_en", "holder_name_ar"):
            sure = [v.value for v in card if v.field == name and v.confidence is HIGH and v.value]
            wanted = sure[0] if sure else None
            if wanted is None and name == "holder_name_en" and row:
                wanted = row.candidate_name
            if wanted is None or not scripts(wanted):
                continue
            for v in self.values:
                page = self.pages[v.doc_id, v.page]
                if v.field != name or v.confidence is not HIGH or not v.value:
                    continue
                if not page.may_be(self.ref.sources.name_checked):
                    continue
                if name_score(wanted, v.value) < self.settings.linking.name_match_min:
                    self._issue(
                        "name_mismatch",
                        Severity.BLOCK,
                        f"{v.doc_id} page {v.page} is in a name that does not match the applicant.",
                    )


def _ukvi(places: Sequence[FieldValue | None]) -> FieldValue | None:
    """The wording "UKVI", wherever each reading put it: test name, UKVI field or module.

    The readers put the same printed line in different fields, so the fields are taken together.
    """
    found: list[ReadValue | None] = [None, None]
    used: list[FieldValue] = []
    for v in places:
        if v is None:
            continue
        for n, side in enumerate((v.first, v.second)):
            if side is not None and names_ukvi(side.raw or "") and found[n] is None:
                found[n] = side
                used.append(v)
    if not used:
        return None
    level = HIGH if all(found) else Confidence.MEDIUM
    if any(LOW_RESOLUTION in v.flags or not all(c.passed for c in v.checks) for v in used):
        level = Confidence.LOW
    return used[0].model_copy(
        update={
            "field": "english_test.is_ukvi",
            "value": "ukvi",
            "first": found[0],
            "second": found[1],
            "confidence": level,
            "checks": tuple(dict.fromkeys(c for v in used for c in v.checks)),
        }
    )


def name_score(a: str, b: str) -> float:
    """Like folder linking, but "Al-Shidi", "Al Shidi" and "Alshidi" are one name."""
    one, other = (" ".join(name_key(plain(n)).replace("-", " ").split()) for n in (a, b))
    return max(fuzz.token_set_ratio(one, other), fuzz.ratio(squash(one), squash(other)))
