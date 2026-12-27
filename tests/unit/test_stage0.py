"""Stage 0 end to end on the made-up applicants, checked against labels.yaml."""

import logging
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml

from autoscreen.ingest.pipeline import IngestRun, run_stage0
from autoscreen.models import IngestResult, Route, Severity, SourceFile
from autoscreen.settings import Settings
from tests.conftest import APPLICANTS, FIXTURES, render_many

LABELS: dict[str, Any] = yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))
ROUTES = (Route.LECTURER_PREP, Route.INTERNAL_REPLACEMENT)
Results = dict[Route, IngestResult]


def _run(route: Route, settings: Settings, cache: Path, root: Path = APPLICANTS) -> IngestRun:
    return run_stage0(root, route, FIXTURES / "applicants.xlsx", settings, cache)


@pytest.fixture(scope="module")
def results(settings: Settings, page_cache: Path) -> Results:
    # Fill the cache first, each distinct file once: two copies would write the same entry.
    files = {p.read_bytes(): p for p in sorted(APPLICANTS.glob("*/*/*"))}
    render_many(files.values(), settings, page_cache)
    return {route: _run(route, settings, page_cache).result for route in ROUTES}


def _labelled(results: Results) -> list[tuple[IngestResult, SourceFile, dict[str, Any]]]:
    out = []
    for route, res in results.items():
        by_name = {f.rel_path.rsplit("/", 1)[-1]: f for a in res.applicants for f in a.files}
        for a in LABELS["applicants"]:
            if a["route"] == route:
                out += [(res, by_name[lf["file"]], lf) for lf in a["files"]]
    assert out
    return out


def test_applicants_and_register_links(results: Results) -> None:
    for route, res in results.items():
        want = [
            (a["application_number"], a["register_sno"])
            for a in LABELS["applicants"]
            if a["route"] == route
        ]
        got = [(a.applicant_id, a.register_row and a.register_row.sno) for a in res.applicants]
        assert got == want
    lp, ir = (results[r] for r in ROUTES)
    assert [r.sno for r in lp.register_rows_without_folder] == LABELS[
        "register_rows_without_folder"
    ]
    assert ir.register_rows_without_folder == ()
    assert lp.skipped_files == tuple(LABELS["skipped_files"])
    variant = next(a for a in ir.applicants if a.applicant_id == "900107")
    assert variant.link_score is not None and 90 <= variant.link_score < 100


def test_files_match_labels(results: Results) -> None:
    checked = {"duplicate", "filename_unparsed", "format_mismatch", "unreadable"}
    for _, sf, lf in _labelled(results):
        got = set(sf.flags) | ({"duplicate"} if sf.duplicate_of else set())
        assert got & checked == set(lf.get("flags", [])) & checked, lf["file"]
        assert (sf.real_format, sf.slot_label) == (lf["real_format"], lf["slot"]), lf["file"]


def test_pages_match_labels(results: Results) -> None:
    for res, sf, lf in _labelled(results):
        pages = res.pages.get(sf.file_id, ())
        want = [] if sf.duplicate_of else [p["page"] for p in lf["pages"]]
        assert [p.page for p in pages] == want, lf["file"]
        assert all(bool(p.text_layer) == lf["text_layer"] for p in pages), lf["file"]


def test_scenarios(results: Results) -> None:
    found = {}
    for res, sf, lf in _labelled(results):
        found.update({s: res.pages[sf.file_id] for s in lf.get("scenarios", [])})
    assert found["sideways_certificate"][0].rotation in (90, 270)
    assert found["arabic_certificate_both_calendars"][0].rotation == 0
    assert "low_resolution" in found["very_small_id_card"][0].flags
    assert found["oversized_pdf_page"][0].source_size == (2229, 3313)
    assert max(found["oversized_pdf_page"][0].image_size) == 2000


def test_issue_codes(results: Results) -> None:
    codes = Counter(i.code for r in results.values() for a in r.applicants for i in a.issues)
    codes.update(i.code for r in results.values() for i in r.issues)
    for code in (
        "duplicate_file",
        "filename_unparsed",
        "format_mismatch",
        "unreadable_file",
        "register_row_without_folder",
    ):
        assert codes[code] == 1, code
    assert codes["low_resolution_pages"] >= 1
    assert codes["register_no_match"] == codes["shared_file_across_applicants"] == 0


def test_second_run_is_identical_and_renders_nothing(
    results: Results, settings: Settings, page_cache: Path
) -> None:
    again = _run(Route.LECTURER_PREP, settings, page_cache)
    assert again.result.to_json() == results[Route.LECTURER_PREP].to_json()
    assert again.stats.cache_misses == 0


def test_logs_hold_no_names(
    results: Results, settings: Settings, page_cache: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        _run(Route.LECTURER_PREP, settings, page_cache)
    assert caplog.text
    for a in LABELS["applicants"]:
        assert not any(part in caplog.text for part in a["folder"].split() if len(part) > 2)


def test_two_folders_with_one_application_number_keep_their_own_files(
    settings: Settings, page_cache: Path, tmp_path: Path
) -> None:
    source = APPLICANTS / "LECTURER_PREP"
    wanted = {"Hamad": "*civil_id.pdf", "Aisha": "*ielts_ukvi.pdf"}
    for prefix, pattern in wanted.items():
        folder = next(source.glob(f"{prefix}*"))
        target = tmp_path / "LECTURER_PREP" / folder.name
        target.mkdir(parents=True)
        original = next(folder.glob(pattern))
        shutil.copy(original, target / ("900101" + original.name[6:]))
    res = _run(Route.LECTURER_PREP, settings, page_cache, tmp_path).result
    assert sorted(f.original_name for a in res.applicants for f in a.files) == [
        "civil_id.pdf",
        "ielts_ukvi.pdf",
    ]
    for a in res.applicants:
        assert len(a.files) == 1
        issue = next(i for i in a.issues if i.code == "application_number_shared")
        assert issue.severity is Severity.BLOCK
