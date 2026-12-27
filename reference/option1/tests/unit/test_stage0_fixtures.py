"""Stage 0 end to end on the synthetic fixtures, checked against labels.yaml."""

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from autoscreen.cli import app
from autoscreen.ingest.pipeline import IngestRun, run_stage0
from autoscreen.models import IngestResult, Route, TextSource
from autoscreen.settings import Settings
from tests.conftest import APPLICANTS, FIXTURES

pytestmark = pytest.mark.ocr

LABELS: dict[str, Any] = yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))


def _run(route: Route, settings: Settings, cache_dir: Path) -> IngestRun:
    return run_stage0(APPLICANTS, route, FIXTURES / "applicants.xlsx", settings, cache_dir)


@pytest.fixture(scope="module")
def lp(settings: Settings, ocr_cache_dir: Path) -> IngestResult:
    return _run(Route.LECTURER_PREP, settings, ocr_cache_dir).result


@pytest.fixture(scope="module")
def ir(settings: Settings, ocr_cache_dir: Path) -> IngestResult:
    return _run(Route.INTERNAL_REPLACEMENT, settings, ocr_cache_dir).result


def _labels(route: str) -> list[dict[str, Any]]:
    return [a for a in LABELS["applicants"] if a["route"] == route]


def _all_files(res: IngestResult) -> list[Any]:
    return [f for a in res.applicants for f in a.files]


def test_applicant_ids_and_order(lp: IngestResult, ir: IngestResult) -> None:
    assert [a.applicant_id for a in lp.applicants] == [
        a["application_number"] for a in _labels("LECTURER_PREP")
    ]
    assert [a.applicant_id for a in ir.applicants] == [
        a["application_number"] for a in _labels("INTERNAL_REPLACEMENT")
    ]


def test_every_folder_linked_to_its_register_row(lp: IngestResult, ir: IngestResult) -> None:
    for res, route in ((lp, "LECTURER_PREP"), (ir, "INTERNAL_REPLACEMENT")):
        expected = {a["application_number"]: a["register_sno"] for a in _labels(route)}
        got = {
            a.applicant_id: a.register_row.sno if a.register_row else None for a in res.applicants
        }
        assert got == expected


def test_transliteration_variant_linked_below_100(ir: IngestResult) -> None:
    a7 = next(a for a in ir.applicants if a.applicant_id == "900107")
    assert a7.link_score is not None and 90 <= a7.link_score < 100


def test_register_row_without_folder(lp: IngestResult, ir: IngestResult) -> None:
    assert [r.sno for r in lp.register_rows_without_folder] == LABELS[
        "register_rows_without_folder"
    ]
    assert ir.register_rows_without_folder == ()


def test_lock_file_skipped(lp: IngestResult) -> None:
    assert lp.skipped_files == tuple(LABELS["skipped_files"])


def test_flags_match_labels(lp: IngestResult, ir: IngestResult) -> None:
    stage0_flags = {"duplicate", "filename_unparsed", "format_mismatch", "unreadable"}
    for res, route in ((lp, "LECTURER_PREP"), (ir, "INTERNAL_REPLACEMENT")):
        by_name = {f.rel_path.rsplit("/", 1)[-1]: f for f in _all_files(res)}
        for a in _labels(route):
            for lf in a["files"]:
                sf = by_name[lf["file"]]
                got = set(sf.flags) | ({"duplicate"} if sf.duplicate_of else set())
                assert got & stage0_flags == set(lf.get("flags", [])) & stage0_flags, lf["file"]
                assert sf.real_format == lf["real_format"], lf["file"]
                assert sf.slot_label == lf["slot"], lf["file"]


def test_unparsed_name_still_belongs_to_applicant(ir: IngestResult) -> None:
    a8 = next(a for a in ir.applicants if a.applicant_id == "900108")
    assert any("filename_unparsed" in f.flags for f in a8.files)


def test_page_sources_match_labels(lp: IngestResult, ir: IngestResult) -> None:
    for res, route in ((lp, "LECTURER_PREP"), (ir, "INTERNAL_REPLACEMENT")):
        by_name = {f.rel_path.rsplit("/", 1)[-1]: f for f in _all_files(res)}
        for a in _labels(route):
            for lf in a["files"]:
                sf = by_name[lf["file"]]
                pages = res.pages.get(sf.file_id, ())
                if sf.duplicate_of or "unreadable" in lf.get("flags", []):
                    assert pages == (), lf["file"]
                    continue
                n_pages = max(p for s in lf["segments"] for p in s["pages"])
                assert len(pages) == n_pages, lf["file"]
                want = TextSource.TEXT_LAYER if lf["text_layer"] else TextSource.OCR
                assert {p.source for p in pages} == {want}, lf["file"]


def test_issue_codes(lp: IngestResult, ir: IngestResult) -> None:
    codes = Counter(i.code for res in (lp, ir) for a in res.applicants for i in a.issues)
    codes.update(i.code for res in (lp, ir) for i in res.issues)
    assert codes["duplicate_file"] == 1
    assert codes["filename_unparsed"] == 1
    assert codes["format_mismatch"] == 1
    assert codes["unreadable_file"] == 1
    assert codes["register_row_without_folder"] == 1
    assert codes["register_no_match"] == 0
    assert codes["shared_file_across_applicants"] == 0


def test_deterministic_output(settings: Settings, ocr_cache_dir: Path, lp: IngestResult) -> None:
    again = _run(Route.LECTURER_PREP, settings, ocr_cache_dir)
    assert again.result.to_json() == lp.to_json()
    assert again.stats.cache_misses == 0


def test_cli_inventory_prints_counts_only(
    tmp_path: Path, settings: Settings, ocr_cache_dir: Path, lp: IngestResult
) -> None:
    data = settings.model_dump(mode="json")
    data["paths"]["cache_dir"] = str(ocr_cache_dir)
    sfile = tmp_path / "settings.yaml"
    sfile.write_text(yaml.safe_dump(data), encoding="utf-8")
    out = tmp_path / "out"
    result = CliRunner().invoke(
        app,
        [
            "inventory",
            "--route", "LECTURER_PREP",
            "--input", str(APPLICANTS),
            "--register", str(FIXTURES / "applicants.xlsx"),
            "--out", str(out),
            "--settings", str(sfile),
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "Files" in result.output and "OCR pages" in result.output
    for a in _labels("LECTURER_PREP"):  # no personal data on the console
        assert a["register_name"] not in result.output
        assert a["facts"]["civil_id"] not in result.output
    assert IngestResult.model_validate_json((out / "ingest.json").read_text(encoding="utf-8")) == lp
