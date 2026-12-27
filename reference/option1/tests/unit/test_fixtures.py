"""Checks on the committed synthetic fixtures and their generator."""

import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import openpyxl
import pytest
import yaml

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
REGISTER_COLUMNS = [
    "Sno",
    "Candidate Name",
    "ID",
    "Country",
    "English",
    "JobCode",
    "Specialization",
    "JobType",
    "Program Code",
]
REQUIRED_SCENARIOS = {
    "text_layer_pdf",
    "scanned_pdf",
    "rotated_phone_photo",
    "arabic_certificate",
    "misfiled_icdl_in_ielts_slot",
    "duplicate_upload",
    "combined_equivalency_and_transcript",
    "missing_bachelor_transcript",
}


def _labels() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fixture_generate", FIXTURES / "generate.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses look their module up here
    spec.loader.exec_module(mod)
    return mod


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _register_values(path: Path) -> list[tuple[object, ...]]:
    ws = openpyxl.load_workbook(path, read_only=True).active
    assert ws is not None
    return [tuple(r) for r in ws.iter_rows(values_only=True)]


def test_scenario_coverage() -> None:
    labels = _labels()
    tags = {t for a in labels["applicants"] for t in a["scenarios"]}
    assert tags >= REQUIRED_SCENARIOS
    routes = {a["route"] for a in labels["applicants"]}
    assert routes == {"LECTURER_PREP", "INTERNAL_REPLACEMENT"}
    assert len(labels["applicants"]) == 8


def test_labels_match_files_on_disk() -> None:
    labels = _labels()
    listed = {
        f"{a['route']}/{a['folder']}/{f['file']}" for a in labels["applicants"] for f in a["files"]
    }
    listed |= set(labels["skipped_files"])
    on_disk = set(_tree_hashes(FIXTURES / "applicants"))
    assert listed == on_disk


def test_duplicate_upload_has_identical_bytes() -> None:
    hashes = _tree_hashes(FIXTURES / "applicants")
    a5 = next(a for a in _labels()["applicants"] if "duplicate_upload" in a["scenarios"])
    files = [f"{a5['route']}/{a5['folder']}/{f['file']}" for f in a5["files"]]
    dup_hashes = [hashes[f] for f in files if "graduation_letter" in f]
    assert len(dup_hashes) == 2 and dup_hashes[0] == dup_hashes[1]


def test_register_columns_and_rows() -> None:
    rows = _register_values(FIXTURES / "applicants.xlsx")
    assert list(rows[0]) == REGISTER_COLUMNS
    assert len(rows) == 1 + 8 + 1  # header, one per applicant, one row without a folder
    assert [r[0] for r in rows[1:]] == list(range(1, 10))


def test_no_personal_data_markers() -> None:
    """Every invented civil ID is in the reserved 99xxxxxx range."""
    rows = _register_values(FIXTURES / "applicants.xlsx")
    assert all(str(r[2]).startswith("990001") for r in rows[1:])


def test_generator_reproduces_committed_fixtures(tmp_path: Path) -> None:
    gen = _load_generator()
    if not (gen.FONT_DIR / gen.ARABIC_FONT).exists():
        pytest.skip("Noto Sans Arabic font not available")
    gen.generate(tmp_path)
    assert _tree_hashes(tmp_path / "applicants") == _tree_hashes(FIXTURES / "applicants")
    assert (tmp_path / "labels.yaml").read_bytes() == (FIXTURES / "labels.yaml").read_bytes()
    assert _register_values(tmp_path / "applicants.xlsx") == _register_values(
        FIXTURES / "applicants.xlsx"
    )
