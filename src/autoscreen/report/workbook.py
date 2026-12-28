"""screening_summary.xlsx for the committee (docs/specs/05-results.md). Holds applicant data."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from autoscreen.announcement import Rule, Scope
from autoscreen.models import ApplicantCheck, Classification, Issue, RuleStatus
from autoscreen.reference import Reference
from autoscreen.report.run_folder import candidate, file_names, stems
from autoscreen.verify.compare import used_text

WORKBOOK = "screening_summary.xlsx"
DECISION_COLUMNS = ("Committee decision", "Reviewer", "Reason")
DISCLAIMER = "This is decision support. The recruitment committee makes every decision."
_FONT = "Calibri"
_FILLS = {
    "PASS": "D7EBDD",
    "ELIGIBLE": "D7EBDD",
    "FAIL": "F4D2CD",
    "INELIGIBLE": "F4D2CD",
    "UNKNOWN": "FBE8B8",
    "NEEDS_REVIEW": "FBE8B8",
    "NOT_ASSESSED": "E8EAED",
}
_LEGEND = (
    ("ELIGIBLE", "Every assessed criterion is met. The others remain for the committee."),
    ("INELIGIBLE", "At least one criterion is clearly not met."),
    ("NEEDS_REVIEW", "A person must check: something is missing, unclear or in conflict."),
    ("PASS", "The documents show that the criterion is met."),
    ("FAIL", "The documents show that the criterion is not met."),
    ("UNKNOWN", "The documents or tables do not settle it."),
    ("NOT_ASSESSED", "AutoScreen does not check this criterion."),
)
_HEAD = PatternFill("solid", fgColor="1F3A4D")
_LINE = Border(bottom=Side(style="thin", color="D0D4D9"))
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def write_workbook(
    path: Path,
    applicants: Sequence[ApplicantCheck],
    issues: Sequence[Issue],
    info: Mapping[str, Any],
    ref: Reference,
    rules: Sequence[Rule],
) -> None:
    book = Workbook()
    del book["Sheet"]
    _summary(book, applicants, rules)
    _sheet(
        book,
        "Rule details",
        ("Application", "Name", "Rule", "Title", "Status", "Reason", "Value used", "File", "Page")
        + ("Raw text", "Confidence"),
        (row for a in applicants for row in _details(a, {r.id: r for r in rules}, ref)),
        (13, 26, 12, 30, 15, 70, 22, 34, 7, 34, 13),
    )
    _sheet(
        book,
        "Documents",
        ("Application", "Name", "File", "Pages", "Upload slot", "Detected type", "Level", "Flags"),
        (row for a in applicants for row in _documents(a)),
        (13, 26, 44, 9, 20, 26, 12, 40),
    )
    every = (*issues, *(i for a in applicants for i in a.issues))
    _sheet(
        book,
        "Issues",
        ("Application", "Stage", "Severity", "Code", "Description"),
        ((i.applicant_id or "", i.stage, i.severity.value, i.code, i.message) for i in every),
        (13, 8, 10, 26, 100),
    )
    _sheet(
        book,
        "Not assessed",
        ("Rule", "Title", "Criterion in the announcement"),
        ((r.id, r.title, r.criterion_text) for r in rules if r.scope is Scope.NOT_ASSESSED),
        (14, 36, 110),
    )
    _run_info(book, info)
    book.save(path)
    _same_bytes_every_time(path)


def _put(cell: Any, value: object) -> None:
    """Text stays text: a value read from a document may start with "=", like a formula."""
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
        cell.data_type = "s"
    else:
        cell.value = value


def _sheet(
    book: Workbook,
    title: str,
    header: Sequence[str],
    rows: Iterable[Sequence[object]],
    widths: Sequence[float],
) -> Any:
    sheet = book.create_sheet(title)
    for n, (text, width) in enumerate(zip(header, widths, strict=True), start=1):
        cell = sheet.cell(1, n)
        _put(cell, text)
        cell.fill, cell.font = _HEAD, Font(name=_FONT, bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.column_dimensions[get_column_letter(n)].width = width
    for r, row in enumerate(rows, start=2):
        for n, value in enumerate(row, start=1):
            cell = sheet.cell(r, n)
            _put(cell, value)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = _LINE
            if isinstance(value, str) and value in _FILLS:
                cell.fill = PatternFill("solid", fgColor=_FILLS[value])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_title_rows = "1:1"
    return sheet


def _summary(book: Workbook, applicants: Sequence[ApplicantCheck], rules: Sequence[Rule]) -> None:
    # The rules that were checked come first.
    ordered = sorted(rules, key=lambda r: r.scope is Scope.NOT_ASSESSED)
    first = ("Sno", "Application", "Name", "Route", "Job type", "Specialization")
    header = (*first, "Classification", "Summary reason", *(r.id for r in ordered))
    header = (*header, "Issues", *DECISION_COLUMNS)

    def row(check: ApplicantCheck) -> Sequence[object]:
        reg, done = check.applicant.register_row, check.screening
        status = {r.rule_id: r.status.value for r in done.rule_results} if done else {}
        kind = done.classification.value if done else ""
        why = done.summary_reason.removeprefix(f"{kind}: ") if done else ""
        return (
            *(reg.sno if reg else None, check.applicant.applicant_id, candidate(check)),
            *(check.applicant.route.value, reg.job_type.value if reg and reg.job_type else ""),
            *(reg.specialization or "" if reg else "", kind, why),
            *(status.get(r.id, "") for r in ordered),
            *(len(check.issues), "", "", ""),
        )

    widths = (6, 13, 26, 25, 20, 22, 17, 70, *(15.5 for _ in ordered), 8, 22, 20, 40)
    sheet = _sheet(book, "Summary", header, map(row, applicants), widths)
    sheet.freeze_panes = "D2"
    sheet.row_dimensions[1].height = 32
    for r, name in enumerate(stems(applicants), start=2):
        link = sheet.cell(r, 2)
        link.hyperlink = f"applicants/{name}.html"
        link.font = Font(name=_FONT, color="0B5394", underline="single")
        sheet.cell(r, 7).font = Font(name=_FONT, bold=True)
    column = get_column_letter(header.index(DECISION_COLUMNS[0]) + 1)
    choices = ",".join(c.value for c in Classification)
    choice = DataValidation(type="list", formula1=f'"{choices}"', allow_blank=True)
    choice.add(f"{column}2:{column}{max(2, len(applicants) + 1)}")
    sheet.add_data_validation(choice)


def _details(
    check: ApplicantCheck, rules: Mapping[str, Rule], ref: Reference
) -> Iterable[Sequence[object]]:
    names = file_names(check)
    file_of = {d.doc_id: names[d.file_id] for d in check.documents}
    for r in check.screening.rule_results if check.screening else ():
        if r.status is RuleStatus.NOT_ASSESSED:
            continue
        start = (
            *(check.applicant.applicant_id, candidate(check), r.rule_id),
            *(rules[r.rule_id].title, r.status.value, r.reason),
        )
        if not r.evidence:
            yield (*start, "", "", None, "", "")
        for v in r.evidence:
            both = " | ".join(dict.fromkeys(s.raw for s in (v.first, v.second) if s and s.raw))
            yield (
                *(*start, v.value or "", file_of[v.doc_id], v.page),
                *(used_text(v, ref) or both, v.confidence.value),
            )


def _documents(check: ApplicantCheck) -> Iterable[Sequence[object]]:
    names = file_names(check)
    for d in check.documents:
        level = d.degree_level.value if d.degree_level else ""
        yield (
            *(check.applicant.applicant_id, candidate(check), names[d.file_id]),
            *(" ".join(map(str, d.pages)), d.slot_label or "", d.doc_type.value, level),
            " ".join(d.flags),
        )


def _run_info(book: Workbook, info: Mapping[str, Any]) -> None:
    def flat(data: Mapping[str, Any], before: str = "") -> Iterable[tuple[str, object]]:
        for name, value in sorted(data.items()):
            if isinstance(value, Mapping):
                yield from flat(value, f"{before}{name}: ")
            else:
                yield f"{before}{name}", value

    rows = [("", DISCLAIMER), ("", ""), *_LEGEND, ("", ""), *flat(info)]
    _sheet(book, "Run info", ("Item", "Value"), rows, (60, 90)).auto_filter.ref = None


def _same_bytes_every_time(path: Path) -> None:
    """The library stores the time of writing. Without it, a repeated run gives the same file."""
    with zipfile.ZipFile(path) as old:
        parts = [(name, old.read(name)) for name in old.namelist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as new:
        for name, data in parts:
            if name == "docProps/core.xml":
                stamp = rb"\g<1>" + b"1980-01-01T00:00:00Z"
                data = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*", stamp, data)
            entry = zipfile.ZipInfo(name, _FIXED_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            new.writestr(entry, data)
