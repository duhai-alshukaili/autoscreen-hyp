"""One self-contained page per applicant: every rule beside the page images it rests on
(docs/specs/05-results.md). Holds applicant data."""

from __future__ import annotations

import base64
import io
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup, escape
from PIL import Image

from autoscreen.announcement import Announcement, Scope
from autoscreen.models import ApplicantCheck, FieldValue, PageCheck, ReadValue
from autoscreen.pipeline import CheckRun
from autoscreen.reference import Reference
from autoscreen.report.run_folder import candidate, file_names, stems
from autoscreen.verify.compare import THIRD_DIFFERS, used_text

LONG_EDGE = 1200
_NAMES = {
    "doc_type": "Page type",
    "holder_name_en": "Name in English",
    "holder_name_ar": "Name in Arabic",
    "civil_id_number": "Civil number",
    "date_of_birth": "Birth date",
    "degree_level": "Degree level",
    "institution_country": "Country of the institution",
    "gpa": "GPA",
    "gpa_scale": "GPA scale",
    "english_test.name": "English test",
    "english_test.is_ukvi": "UKVI",
}


def write_pages(
    folder: Path, run: CheckRun, announcement: Announcement, today: date, ref: Reference
) -> None:
    env = Environment(
        loader=PackageLoader("autoscreen.report"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("applicant.html.j2")
    for name, check in zip(stems(run.applicants), run.applicants, strict=True):
        data = _data(check, run, announcement, ref)
        text = template.render(**data, announcement=announcement, today=today.isoformat())
        (folder / f"{name}.html").write_text(text, encoding="utf-8")


def _data(
    check: ApplicantCheck, run: CheckRun, announcement: Announcement, ref: Reference
) -> dict[str, Any]:
    files = file_names(check)
    anchors = {(p.doc_id, p.page): f"page-{n}" for n, p in enumerate(check.pages, start=1)}
    titles = {(p.doc_id, p.page): f"{_apart(files[p.file_id])}, page {p.page}" for p in check.pages}
    by_id = {r.id: r for r in announcement.rules}
    done = check.screening
    assert done is not None, "pages are written only after the rules"

    def cites(values: Iterable[FieldValue]) -> list[dict[str, Any]]:
        """The values with one link for each page."""
        out: dict[tuple[str, int], dict[str, Any]] = {}
        for v in values:
            where = (v.doc_id, v.page)
            start = {"anchor": anchors[where], "where": titles[where], "found": []}
            found = (_title(v), _shown(v, ref) or "not settled")
            out.setdefault(where, start)["found"].append(found)
        return list(out.values())

    used: dict[tuple[str, int], dict[tuple[str, object], tuple[FieldValue, list[str]]]] = {}
    for r in done.rule_results:
        for v in r.evidence:
            on_page = used.setdefault((v.doc_id, v.page), {})
            on_page.setdefault((v.field, v.degree_level), (v, []))[1].append(r.rule_id)

    def page(p: PageCheck) -> dict[str, Any]:
        where = (p.doc_id, p.page)
        cited = [_value(v, rules, ref) for v, rules in used.get(where, {}).values()]
        text = run.texts.get((p.file_id, p.page))
        return {
            "anchor": anchors[where],
            "title": titles[where],
            "types": [t.value if t else "not read" for t in (p.first_type, p.second_type)],
            "flags": p.flags,
            "image": _picture(run.images.get((p.file_id, p.page))),
            "cited": cited,
            "others": [
                _value(v, [], ref)
                for v in check.values
                if (v.doc_id, v.page) == where
                and (v.field, v.degree_level) not in used.get(where, {})
            ],
            "text": _marked(text, [c["value"] for c in cited]) if text else None,
        }

    pages = [page(p) for p in check.pages]
    row = check.applicant.register_row
    return {
        "applicant": check.applicant,
        "name": candidate(check),
        "job_type": row.job_type.value if row and row.job_type else "not in the register",
        "specialization": row.specialization if row else None,
        "verdict": done.classification.value,
        "summary": done.summary_reason.removeprefix(f"{done.classification.value}: "),
        "blocking": [i.code for i in done.blocking_issues],
        "rules": [
            {"rule": by_id[r.rule_id], "result": r, "cites": cites(r.evidence)}
            for r in done.rule_results
            if by_id[r.rule_id].scope is not Scope.NOT_ASSESSED
        ],
        "not_assessed": [
            by_id[r.rule_id]
            for r in done.rule_results
            if by_id[r.rule_id].scope is Scope.NOT_ASSESSED
        ],
        "conflicts": [
            {"name": field_name(c.field), "cites": cites(c.values)} for c in check.facts.conflicts
        ],
        "evidence": [p for p in pages if p["cited"]],
        "other_pages": [p for p in pages if not p["cited"]],
        "documents": [(_apart(files[d.file_id]), d) for d in check.documents],
        "required": [(k.replace("_", " "), v.value) for k, v in check.inventory.required.items()],
        "issues": [(i, _with_names(i.message, check, files)) for i in check.issues],
    }


def _apart(name: str) -> str:
    """An Arabic file name would otherwise mix with the text after it (Unicode isolates)."""
    return f"\u2066{name}\u2069"


def field_name(field: str) -> str:
    plain = field.split(".")[-1].replace("_", " ")
    return _NAMES.get(field, plain[:1].upper() + plain[1:])


def _title(v: FieldValue) -> str:
    return field_name(v.field) + (f" ({v.degree_level.value.lower()})" if v.degree_level else "")


def _shown(v: FieldValue, ref: Reference) -> str | None:
    """As printed. None when nothing is settled."""
    if v.value is None:
        return None
    printed = next((s.raw for s in (v.first, v.second) if s and s.raw), None)
    return used_text(v, ref) or printed or v.value


def _value(v: FieldValue, rules: Sequence[str], ref: Reference) -> dict[str, Any]:
    def side(s: ReadValue | None) -> dict[str, str | None]:
        # A reader without a label may return the name of the schema field, such as "gpa_scale".
        label = s.label if s and s.label and "_" not in s.label and s.label != s.raw else None
        return {"raw": s.raw if s else None, "label": label}

    return {
        "name": _title(v),
        "value": _shown(v, ref),
        "confidence": v.confidence.value,
        "first": side(v.first),
        "second": side(v.second),
        "third": v.third if THIRD_DIFFERS in v.flags else None,
        "failed": [c.check_id for c in v.checks if not c.passed],
        "passed": [c.check_id for c in v.checks if c.passed],
        "flags": [f for f in v.flags if f != THIRD_DIFFERS],
        "rules": rules,
    }


def _picture(path: Path | None) -> str | None:
    """A smaller copy of the upright page, inside the file. None when the cache lost it."""
    if path is None or not path.is_file():
        return None
    with Image.open(path) as image:
        small = image.convert("RGB")
    small.thumbnail((LONG_EDGE, LONG_EDGE))
    out = io.BytesIO()
    small.save(out, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def _marked(text: str, values: Sequence[str | None]) -> Markup:
    """The transcription with the cited values highlighted, where they stand word for word."""
    wanted = sorted({v for v in values if v}, key=lambda v: (-len(v), v))
    if not wanted:
        return escape(text)
    parts = re.split(f"({'|'.join(map(re.escape, wanted))})", text)
    return Markup("").join(
        Markup("<mark>{}</mark>").format(p) if n % 2 else escape(p) for n, p in enumerate(parts)
    )


def _with_names(message: str, check: ApplicantCheck, files: Mapping[str, str]) -> str:
    """File names in place of the internal ids."""
    for d in check.documents:
        message = message.replace(d.doc_id, files[d.file_id])
    for file_id, name in files.items():
        message = message.replace(file_id, name)
    return message
