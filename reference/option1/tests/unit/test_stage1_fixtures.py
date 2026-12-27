"""Stage 1 end to end on the synthetic fixtures, checked against labels.yaml."""

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from autoscreen.classify.evaluate import confusion_matrix, cross_level_errors
from autoscreen.cli import app
from autoscreen.models import DocType, InventoryStatus, Route, Stage1Result
from autoscreen.settings import Settings
from tests.conftest import APPLICANTS, FIXTURES
from tests.stage1_eval import ROUTES, RouteRun, doc_pairs, label_files, page_pairs, run_route

pytestmark = pytest.mark.ocr

STAGE1_FLAGS = {"misfiled", "multi_document_file", "duplicate", "slot_conflict"}


@pytest.fixture(scope="module")
def runs(settings: Settings, ocr_cache_dir: Path) -> dict[Route, RouteRun]:
    return {r: run_route(r, settings, ocr_cache_dir) for r in ROUTES}


def test_every_labelled_segment_detected(runs: dict[Route, RouteRun]) -> None:
    wrong = [
        (p.file, p.pages, p.label, p.detected)
        for r in ROUTES
        for p in doc_pairs(runs[r], r)
        if p.label != p.detected
    ]
    assert wrong == []


def test_no_cross_level_degree_confusion(runs: dict[Route, RouteRun]) -> None:
    pairs = [(p.label, p.detected) for r in ROUTES for p in page_pairs(runs[r], r)]
    assert cross_level_errors(confusion_matrix(pairs)) == 0


def test_stage1_flags_match_labels(runs: dict[Route, RouteRun]) -> None:
    for r in ROUTES:
        for p, (_, lf) in zip(doc_pairs(runs[r], r), _segment_labels(r), strict=True):
            want = set(lf.get("flags", [])) & STAGE1_FLAGS
            assert set(p.flags) & STAGE1_FLAGS == want, p.file


def _segment_labels(route: Route) -> list[tuple[str, dict]]:  # type: ignore[type-arg]
    return [(n, lf) for n, lf in label_files(route) for _ in lf["segments"]]


def test_icdl_in_ielts_slot_is_other_cert_and_misfiled(runs: dict[Route, RouteRun]) -> None:
    p = next(p for p in doc_pairs(runs[Route.LECTURER_PREP], Route.LECTURER_PREP)
             if "ICDL" in p.file)  # fmt: skip
    assert p.detected == "OTHER_CERT" and "misfiled" in p.flags


def test_combined_file_splits(runs: dict[Route, RouteRun]) -> None:
    pairs = [p for p in doc_pairs(runs[Route.LECTURER_PREP], Route.LECTURER_PREP)
             if "equivalency_and_transcript" in p.file]  # fmt: skip
    assert [(p.detected, p.pages) for p in pairs] == [
        ("EQUIVALENCY", (1,)),
        ("BACHELOR_TRANSCRIPT", (2, 3)),
    ]


def test_photo_is_never_a_degree(runs: dict[Route, RouteRun]) -> None:
    r = Route.INTERNAL_REPLACEMENT
    p = next(p for p in page_pairs(runs[r], r) if p.file.endswith("photo.jpg"))
    assert p.detected in {"PHOTO", "UNKNOWN"}


def _inv(run: RouteRun, applicant: str) -> dict[str, InventoryStatus]:
    return next(i for i in run.stage1.inventories if i.applicant_id == applicant).required


def test_inventories(runs: dict[Route, RouteRun]) -> None:
    lp, ir = runs[Route.LECTURER_PREP], runs[Route.INTERNAL_REPLACEMENT]
    P, M, D = InventoryStatus.PRESENT, InventoryStatus.MISSING, InventoryStatus.DUPLICATE
    assert _inv(lp, "900101") == {"national_id": P, "bachelor_certificate": P,
                                  "bachelor_transcript": P, "english_proof": P}  # fmt: skip
    assert _inv(lp, "900102")["english_proof"] == M  # ICDL is not English proof
    assert _inv(lp, "900104")["english_proof"] == M  # exemption is Stage 3's call
    assert _inv(lp, "900105")["bachelor_certificate"] == D
    assert _inv(lp, "900105")["bachelor_transcript"] == M
    assert "phd_certificate" not in _inv(ir, "900106")  # Lecturer
    i7 = _inv(ir, "900107")  # Assistant Professor
    assert i7["phd_certificate"] == P and i7["phd_transcript"] == M
    assert _inv(ir, "900108")["master_certificate"] == M  # the only copy is corrupt
    i8 = next(i for i in ir.stage1.inventories if i.applicant_id == "900108")
    unknown_types = {d.doc_type for d in ir.stage1.documents if d.doc_id in i8.unknowns}
    assert unknown_types == {DocType.UNREADABLE}


def test_deterministic(
    settings: Settings, ocr_cache_dir: Path, runs: dict[Route, RouteRun]
) -> None:
    for r in ROUTES:
        again = run_route(r, settings, ocr_cache_dir)
        assert again.stage1.to_json() == runs[r].stage1.to_json()


def test_cli_writes_classification(tmp_path: Path, settings: Settings, ocr_cache_dir: Path,
                                   runs: dict[Route, RouteRun]) -> None:  # fmt: skip
    data = settings.model_dump(mode="json")
    data["paths"]["cache_dir"] = str(ocr_cache_dir)
    sfile = tmp_path / "settings.yaml"
    sfile.write_text(yaml.safe_dump(data), encoding="utf-8")
    out = tmp_path / "out"
    args = ["inventory", "--route", "LECTURER_PREP", "--input", str(APPLICANTS),
            "--register", str(FIXTURES / "applicants.xlsx"), "--out", str(out),
            "--settings", str(sfile)]  # fmt: skip
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "Documents by detected type" in result.output and "misfiled" in result.output
    text = (out / "classification.json").read_text(encoding="utf-8")
    assert Stage1Result.model_validate_json(text) == runs[Route.LECTURER_PREP].stage1
    again = CliRunner().invoke(app, args)
    assert again.exit_code == 1 and "refusing to overwrite" in again.output
