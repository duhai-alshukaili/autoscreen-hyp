"""Write the outcome of Stages 0 to 4. Every file here holds applicant data."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from autoscreen.announcement import Rule
from autoscreen.models import (
    ApplicantCheck,
    ApplicantFacts,
    Confidence,
    FieldValue,
    Issue,
    PageCheck,
    PageType,
)
from autoscreen.reference import Reference
from autoscreen.verify.compare import used_text

FIELDS_CSV = "fields.csv"
FIELD_COLUMNS = (
    *("applicant", "file", "page", "route", "field", "degree_level", "value", "printed"),
    *("confidence", "fact", "first", "first_label", "second", "second_label", "third"),
    *("failed_checks", "passed_checks", "flags"),
)
_DOCUMENTS = ("applicant", "file", "pages", "type", "level", "slot", "flags")
_ISSUES = ("applicant", "stage", "severity", "code", "message")
_REQUIRED = ("applicant", "requirement", "status")
_SCREENING = ("sno", "applicant", "name", "job_type", "classification", "summary_reason")
_RULES = (
    *("applicant", "rule", "title", "severity", "status", "reason", "confidence"),
    *("value", "printed", "file", "page"),
)


def write_run(
    folder: Path,
    applicants: Sequence[ApplicantCheck],
    issues: Sequence[Issue],
    info: Mapping[str, object],
    ref: Reference,
    rules: Sequence[Rule] = (),
) -> None:
    """``folder`` must not exist: an earlier run is never overwritten."""
    (folder / "applicants").mkdir(parents=True)
    for name, check in zip(stems(applicants), applicants, strict=True):
        path = folder / "applicants" / f"{name}.json"
        path.write_text(check.to_json() + "\n", encoding="utf-8")
    _table(folder / FIELDS_CSV, FIELD_COLUMNS, (r for a in applicants for r in field_rows(a, ref)))
    _table(folder / "documents.csv", _DOCUMENTS, (r for a in applicants for r in _documents(a)))
    _table(
        folder / "checklist.csv",
        _REQUIRED,
        (
            (a.applicant.applicant_id, name, status.value)
            for a in applicants
            for name, status in a.inventory.required.items()
        ),
    )
    every = (*issues, *(i for a in applicants for i in a.issues))
    _table(
        folder / "issues.csv",
        _ISSUES,
        ((i.applicant_id or "", i.stage, i.severity.value, i.code, i.message) for i in every),
    )
    if rules:
        _table(folder / "screening.csv", _SCREENING, (_verdict(a) for a in applicants))
        by_id = {r.id: r for r in rules}
        rows = (row for a in applicants for row in _rule_rows(a, by_id, ref))
        _table(folder / "rules.csv", _RULES, rows)
    text = json.dumps(info, indent=2, sort_keys=True, ensure_ascii=False)
    (folder / "run.json").write_text(text + "\n", encoding="utf-8")


def stems(applicants: Sequence[ApplicantCheck]) -> list[str]:
    """File names in applicants/, in the same order. Two folders may share one number."""
    out: list[str] = []
    for check in applicants:
        name = re.sub(r"[^\w-]+", "_", check.applicant.applicant_id)
        while name in out:
            name += "_2"
        out.append(name)
    return out


def file_names(check: ApplicantCheck) -> dict[str, str]:
    """The names the applicant gave. Files that share one also show the upload slot."""
    files = check.applicant.files
    count = Counter(f.original_name for f in files)
    out: dict[str, str] = {}
    for f in files:
        name = f.original_name
        if count[name] > 1:
            name = f"{name} ({(f.slot_label or 'no slot').strip('_').replace('_', ' ')})"
        out[f.file_id] = name if name not in out.values() else f"{name} [{f.file_id}]"
    return out


def _table(path: Path, header: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def candidate(check: ApplicantCheck) -> str:
    row = check.applicant.register_row
    return row.candidate_name if row else check.applicant.folder_name


def _verdict(check: ApplicantCheck) -> Sequence[object]:
    row, done = check.applicant.register_row, check.screening
    return (
        *(row.sno if row else "", check.applicant.applicant_id),
        candidate(check),
        row.job_type.value if row and row.job_type else "",
        *((done.classification.value, done.summary_reason) if done else ("", "")),
    )


def _rule_rows(
    check: ApplicantCheck, rules: Mapping[str, Rule], ref: Reference
) -> Iterable[Sequence[object]]:
    """One row for each value a rule rests on, and one for a rule without any."""
    paths = {f.file_id: f.rel_path for f in check.applicant.files}
    file_of = {d.doc_id: paths[d.file_id] for d in check.documents}
    for r in check.screening.rule_results if check.screening else ():
        rule = rules[r.rule_id]
        level = r.confidence.value if r.confidence else ""
        start = (check.applicant.applicant_id, r.rule_id, rule.title, rule.severity.value)
        for v in r.evidence or (None,):
            seen = ("", "", "", "")
            if v is not None:
                both = " | ".join(dict.fromkeys(s.raw for s in (v.first, v.second) if s and s.raw))
                seen = (v.value or "", used_text(v, ref) or both, file_of[v.doc_id], str(v.page))
            yield (*start, r.status.value, r.reason, level, *seen)


def _documents(check: ApplicantCheck) -> Iterable[Sequence[object]]:
    paths = {f.file_id: f.rel_path for f in check.applicant.files}
    for d in check.documents:
        level = d.degree_level.value if d.degree_level else ""
        numbers = " ".join(map(str, d.pages))
        yield (
            *(check.applicant.applicant_id, paths[d.file_id], numbers, d.doc_type.value),
            *(level, d.slot_label or "", " ".join(d.flags)),
        )


def used_facts(facts: ApplicantFacts) -> list[FieldValue]:
    """Every value the facts rest on. Conflicts are listed apart and are not among them."""
    out = [facts.identity.civil_id, facts.identity.dob, facts.identity.nationality]
    for d in facts.degrees:
        out += [d.level_evidence, d.title, d.major, d.institution, d.country, d.award_date]
        out.append(d.gpa_raw)
    for e in facts.english:
        out += [e.overall, e.test_date, e.is_ukvi, e.module, *e.sections.values()]
    return [v for v in out if v is not None]


def field_rows(check: ApplicantCheck, ref: Reference) -> Iterable[Sequence[object]]:
    """A row for the type of every page, then one for every value on it."""
    paths = {f.file_id: f.rel_path for f in check.applicant.files}
    facts = {
        (v.doc_id, v.page, v.field, v.degree_level)
        for v in used_facts(check.facts)
        if v.confidence is Confidence.HIGH
    }
    by_page: dict[tuple[str, int], list[FieldValue]] = {}
    for v in check.values:
        by_page.setdefault((v.doc_id, v.page), []).append(v)
    for p in check.pages:
        start = (check.applicant.applicant_id, paths[p.file_id], p.page, p.route.value)
        yield (*start, "doc_type", "", *_type_cells(p))
        for v in by_page.get((p.doc_id, p.page), []):
            yield (
                *start,
                *(v.field, v.degree_level.value if v.degree_level else ""),
                *(v.value or "", used_text(v, ref) or "", v.confidence.value),
                "y" if (v.doc_id, v.page, v.field, v.degree_level) in facts else "",
                *(cell for s in (v.first, v.second) for cell in _side(s)),
                v.third or "",
                " ".join(c.check_id for c in v.checks if not c.passed),
                " ".join(c.check_id for c in v.checks if c.passed),
                " ".join(v.flags),
            )


def _side(side: object) -> tuple[str, str]:
    raw, label = getattr(side, "raw", None), getattr(side, "label", None)
    return raw or "", label or ""


def _type_cells(p: PageCheck) -> tuple[str, ...]:
    a, b = p.first_type, p.second_type
    kind = next((t for t in (a, b) if t not in (None, PageType.UNKNOWN)), PageType.UNKNOWN)
    if a is None and b is None:
        level = Confidence.LOW
    elif a is None or b is None:
        level = Confidence.MEDIUM
    else:
        level = Confidence.HIGH if a is b else Confidence.CONFLICT
    failed = [f"{r}_failed" for r, t in (("first", a), ("second", b)) if t is None]
    text = kind.value if a or b else ""
    return (
        *(text, text, level.value, ""),
        *(a.value if a else "", "", b.value if b else "", "", ""),
        *("", "", " ".join((*p.flags, *failed))),
    )
