"""The committee's workbook and pages, on made-up applicants read perfectly."""

import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from PIL import Image

from autoscreen.announcement import load_announcement
from autoscreen.models import FieldValue, Route
from autoscreen.pipeline import CheckRun
from autoscreen.report.html import _marked, write_pages
from autoscreen.report.run_folder import file_names
from autoscreen.report.workbook import write_workbook
from tests.conftest import REPO_ROOT
from tests.unit.tables import REFERENCE
from tests.unit.test_screening import LABELS, TABLES, checked_and_screened

ROUTE = Route.LECTURER_PREP
RULES = load_announcement(ROUTE, REPO_ROOT / "config" / "announcements")
TODAY = date(2026, 12, 28)
EVIL = '=HYPERLINK("http://x")<script>alert(1)</script>\x07'


@pytest.fixture(scope="module")
def picture(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("cache") / "page.png"
    Image.new("RGB", (1500, 2000), "white").save(path)
    return path


def run_of(settings: Any, picture: Path, *numbers: str) -> CheckRun:
    wanted = [a for a in LABELS if a["application_number"] in numbers]
    done = tuple(checked_and_screened(a, settings, TABLES) for a in wanted)
    images = {(p.file_id, p.page): picture for a in done for p in a.pages}
    return CheckRun(done, (), {}, {}, images)


def workbook(path: Path, run: CheckRun) -> Path:
    info = {"counts": {"applicants": 2}, "route": ROUTE.value}
    write_workbook(path, run.applicants, run.issues, info, REFERENCE, RULES.rules)
    return path


def pages(folder: Path, run: CheckRun) -> dict[str, str]:
    folder.mkdir()
    write_pages(folder, run, RULES, TODAY, REFERENCE)
    return {p.stem: p.read_text(encoding="utf-8") for p in folder.iterdir()}


def test_workbook(settings: Any, picture: Path, tmp_path: Path) -> None:
    run = run_of(settings, picture, "900102", "900103")
    path = workbook(tmp_path / "a.xlsx", run)
    book = load_workbook(path)
    assert book.sheetnames == [
        *("Summary", "Rule details", "Documents", "Issues", "Not assessed", "Run info")
    ]
    rows = list(book["Summary"].iter_rows(values_only=True))
    got = [dict(zip(rows[0], r, strict=True)) for r in rows[1:]]
    assert [r["Classification"] for r in got] == ["INELIGIBLE", "ELIGIBLE"]
    assert (got[0]["LP-GPA"], got[0]["LP-MED"]) == ("FAIL", "NOT_ASSESSED")
    assert rows[0][-3:] == ("Committee decision", "Reviewer", "Reason")
    assert rows[1][-3:] == (None, None, None)
    assert book["Summary"]["B2"].hyperlink.target == "applicants/900102.html"
    unchecked = {r[0] for r in book["Not assessed"].iter_rows(min_row=2, values_only=True)}
    assert {"LP-MED", "LP-CONDUCT"} <= unchecked
    assert workbook(tmp_path / "b.xlsx", run).read_bytes() == path.read_bytes()


class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.targets: list[str] = []
        self.ids: list[str] = []
        self.tags: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        for name, value in attrs:
            if name in ("href", "src"):
                self.targets.append(value or "")
            if name == "id":
                self.ids.append(value or "")


def test_page_is_self_contained_and_every_link_works(
    settings: Any, picture: Path, tmp_path: Path
) -> None:
    run = run_of(settings, picture, "900102", "900103")
    made = pages(tmp_path / "a", run)
    assert sorted(made) == ["900102", "900103"]
    for check, text in zip(run.applicants, made.values(), strict=False):
        found = Links()
        found.feed(text)
        assert not found.tags & {"script", "link", "iframe"}
        inside = [t for t in found.targets if t.startswith("#")]
        assert inside and {t[1:] for t in inside} <= set(found.ids)
        rest = [t for t in found.targets if not t.startswith("#")]
        assert rest and all(t.startswith("data:image/jpeg;base64,") for t in rest)
        assert len(rest) == len(check.pages)  # each page once
        assert not re.search(r"https?://|url\(|@import", text)
        assert "The recruitment committee makes every decision" in text
        for rule in RULES.rules:
            assert rule.id in text
    assert made["900102"].index("INELIGIBLE") < made["900102"].index("Criteria")
    assert pages(tmp_path / "b", run) == made


def test_text_from_a_document_cannot_act(settings: Any, picture: Path, tmp_path: Path) -> None:
    """A document may hold a formula, HTML or control characters."""
    run = run_of(settings, picture, "900103")
    check = run.applicants[0]
    assert check.screening
    first = check.screening.rule_results[0]
    value: FieldValue = first.evidence[0].model_copy(update={"value": EVIL, "first": None})
    results = (
        first.model_copy(update={"evidence": (value,), "reason": EVIL}),
        *check.screening.rule_results[1:],
    )
    screening = check.screening.model_copy(update={"rule_results": results})
    row = check.applicant.register_row
    assert row
    named = row.model_copy(update={"candidate_name": EVIL})
    who = check.applicant.model_copy(update={"register_row": named})
    bad = check.model_copy(update={"screening": screening, "applicant": who})
    run = CheckRun((bad,), (), {}, {}, run.images)

    book = load_workbook(workbook(tmp_path / "a.xlsx", run))
    cells = [c for sheet in book for r in sheet.iter_rows() for c in r]
    assert any(str(c.value).startswith("=HYPERLINK") for c in cells)
    assert not [c for c in cells if c.data_type == "f"]
    text = pages(tmp_path / "a", run)["900103"]
    assert "<script" not in text and "&lt;script&gt;" in text


def test_a_lost_image_does_not_stop_the_report(settings: Any, tmp_path: Path) -> None:
    run = run_of(settings, tmp_path / "gone.png", "900103")
    assert "no longer in the cache" in pages(tmp_path / "a", run)["900103"]


def test_files_of_one_name_can_be_told_apart(settings: Any, picture: Path) -> None:
    (check,) = run_of(settings, picture, "900113").applicants
    names = sorted(file_names(check).values())
    assert "certificate.pdf (Bachelor)" in names and "certificate.pdf (Master)" in names
    assert len(set(names)) == len(names)


def test_transcription_marks_the_value() -> None:
    got = str(_marked("a <b> جيد جدا\n3.25", ["3.25", "جيد جدا", None]))
    assert got == "a &lt;b&gt; <mark>جيد جدا</mark>\n<mark>3.25</mark>"
