"""Checks on the committed synthetic fixtures and their generator."""

import hashlib
import importlib.util
import io
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import openpyxl
import pymupdf
import pytest
import yaml
from PIL import Image

from autoscreen.models import DegreeReading, DocType, PageType, PageValues

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
LABELS: dict[str, Any] = yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))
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
# The documents asked for in SETUP.md, Phase 1.
REQUIRED_SCENARIOS = {
    "english_certificate",
    "arabic_certificate_both_calendars",
    "sideways_certificate",
    "bilingual_graduation_notice",
    "transcript_semester_and_cumulative_gpa",
    "page_with_two_degrees",
    "patterned_background",
    "very_small_id_card",
    "id_card_back_with_mrz",
    "ielts_candidate_number_and_name_boxes",
    "oversized_pdf_page",
    "misfiled_icdl_in_ielts_slot",
}


def _files() -> Iterator[tuple[dict[str, Any], dict[str, Any], Path]]:
    for a in LABELS["applicants"]:
        for f in a["files"]:
            yield a, f, FIXTURES / "applicants" / a["route"] / a["folder"] / f["file"]


def _tagged(scenario: str) -> tuple[dict[str, Any], Path]:
    """The one file that carries ``scenario``."""
    found = [(f, p) for _, f, p in _files() if scenario in f.get("scenarios", [])]
    assert len(found) == 1, scenario
    return found[0]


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


# --- the set as a whole -----------------------------------------------------


def test_every_requested_document_is_present() -> None:
    tags = {t for a in LABELS["applicants"] for t in a["scenarios"]}
    tags |= {t for _, f, _ in _files() for t in f.get("scenarios", [])}
    assert tags >= REQUIRED_SCENARIOS
    assert {a["route"] for a in LABELS["applicants"]} == {"LECTURER_PREP", "INTERNAL_REPLACEMENT"}
    assert len(LABELS["applicants"]) == 16


def test_labels_match_files_on_disk() -> None:
    listed = {p.relative_to(FIXTURES / "applicants").as_posix() for _, _, p in _files()}
    listed |= set(LABELS["skipped_files"])
    assert listed == set(_tree_hashes(FIXTURES / "applicants"))


def test_register_columns_and_rows() -> None:
    rows = _register_values(FIXTURES / "applicants.xlsx")
    assert list(rows[0]) == REGISTER_COLUMNS
    assert [r[0] for r in rows[1:]] == list(
        range(1, 18)
    )  # sixteen applicants, row 9 without a folder


def test_civil_numbers_are_in_the_invented_range() -> None:
    rows = _register_values(FIXTURES / "applicants.xlsx")
    assert all(str(r[2]).startswith("990001") for r in rows[1:])
    printed = [pg["values"].get("civil_id_number") for _, f, _ in _files() for pg in f["pages"]]
    assert all(v.startswith("990001") for v in printed if v is not None)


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


# --- page labels ------------------------------------------------------------


def test_page_labels_use_the_reading_schema() -> None:
    for _, f, _ in _files():
        for pg in f["pages"]:
            PageType(pg["page_type"])
            assert set(pg["values"]) <= set(PageValues.model_fields), f["file"]
            for d in pg["values"].get("degrees", []):
                assert set(d) <= set(DegreeReading.model_fields), f["file"]
        for s in f["segments"]:
            DocType(s["doc_type"])


def test_labels_cover_every_page() -> None:
    for _, f, path in _files():
        if "unreadable" in f.get("flags", []):
            assert f["pages"] == []
            continue
        with pymupdf.open(stream=path.read_bytes()) as doc:
            assert [pg["page"] for pg in f["pages"]] == list(range(1, len(doc) + 1)), f["file"]


def test_traps_differ_from_the_right_answer() -> None:
    for _, f, _ in _files():
        for pg in f["pages"]:
            degrees = pg["values"].get("degrees", [])
            for name, wrong in pg.get("traps", {}).items():
                right = {pg["values"].get(name), *(d.get(name) for d in degrees)}
                assert not right & set(wrong), (f["file"], name)


def test_text_layer_pdfs_contain_their_labelled_values() -> None:
    checked = 0
    for _, f, path in _files():
        if not f["text_layer"]:
            continue
        with pymupdf.open(path) as doc:
            text = " ".join(doc[0].get_text().split())
        for d in f["pages"][0]["values"].get("degrees", []):
            for name, value in d.items():
                if name != "degree_level":
                    assert value in text, (f["file"], name)
                    checked += 1
    assert checked > 10


# --- the individual documents -----------------------------------------------


def test_sideways_certificate_is_the_upright_one_turned() -> None:
    _, sideways = _tagged("sideways_certificate")
    _, upright = _tagged("arabic_certificate_both_calendars")
    with Image.open(sideways) as a, Image.open(upright) as b:
        assert a.width > a.height and b.height > b.width
        assert not a.getexif()
        turned = a.transpose(Image.Transpose.ROTATE_270)  # 90 degrees clockwise
        assert turned.tobytes() == b.tobytes()


def test_arabic_certificate_has_both_calendars() -> None:
    f, _ = _tagged("arabic_certificate_both_calendars")
    pg = f["pages"][0]
    assert pg["values"]["degrees"][0]["award_date"] == "١٥/٠٦/٢٠١٨"
    assert pg["also_printed"]["award_date"] == ["٠١/١٠/١٤٣٩"]


def test_transcripts_have_semester_gpas_and_a_student_number() -> None:
    for _, f, _ in _files():
        for pg in f["pages"]:
            if pg["page_type"] == "TRANSCRIPT":
                assert len(pg["traps"]["gpa"]) >= 3, f["file"]
                assert pg["traps"]["civil_id_number"] == pg["values"]["other_id_numbers"]
                assert len(pg["values"]["other_id_numbers"][0]) == 8  # as long as a civil number


def test_two_degrees_on_one_page() -> None:
    f, _ = _tagged("page_with_two_degrees")
    levels = [d["degree_level"] for d in f["pages"][0]["values"]["degrees"]]
    assert levels == ["BACHELOR", "MASTER"]


def test_very_small_id_card() -> None:
    _, path = _tagged("very_small_id_card")
    with Image.open(path) as img:
        assert 340 <= max(img.size) <= 400


def test_oversized_page() -> None:
    _, path = _tagged("oversized_pdf_page")
    with pymupdf.open(path) as doc:
        assert (round(doc[0].rect.width), round(doc[0].rect.height)) == (2229, 3313)


def test_patterned_background_is_in_color() -> None:
    _, path = _tagged("patterned_background")
    with pymupdf.open(path) as doc:
        img = Image.open(io.BytesIO(doc[0].get_pixmap(dpi=50).tobytes("png")))
    saturation = img.convert("HSV").getchannel("S")
    tinted = sum(saturation.histogram()[15:])
    assert tinted > 0.3 * img.width * img.height


def test_duplicate_upload_has_identical_bytes() -> None:
    pairs = [p.read_bytes() for a, _, p in _files() if "duplicate_upload" in a["scenarios"]
             and "graduation_notice" in p.name]  # fmt: skip
    assert len(pairs) == 2 and pairs[0] == pairs[1]


# --- machine-readable zone --------------------------------------------------


def _check_digit(text: str) -> str:
    """ICAO Doc 9303 part 3, section 4.9: weights 7, 3, 1; A-Z are 10 to 35; '<' is 0."""
    values = [0 if c == "<" else int(c, 36) for c in text]
    return str(sum(v * (7, 3, 1)[i % 3] for i, v in enumerate(values)) % 10)


def _td1_is_valid(lines: list[str]) -> bool:
    one, two, three = lines
    return (
        len(one) == len(two) == len(three) == 30
        and one[14] == _check_digit(one[5:14])
        and two[6] == _check_digit(two[:6])
        and two[14] == _check_digit(two[8:14])
        and two[29] == _check_digit(one[5:30] + two[:7] + two[8:15] + two[18:29])
    )


def test_zone_checker_on_the_icao_specimen() -> None:
    """The specimen card printed in ICAO Doc 9303 part 5."""
    specimen = [
        "I<UTOD231458907<<<<<<<<<<<<<<<",
        "7408122F1204159UTO<<<<<<<<<<<6",
        "ERIKSSON<<ANNA<MARIA<<<<<<<<<<",
    ]
    assert _td1_is_valid(specimen)
    assert not _td1_is_valid([specimen[0], specimen[1].replace("740812", "740813"), specimen[2]])


def test_id_card_back_zone_is_valid_and_matches_the_front() -> None:
    f, _ = _tagged("id_card_back_with_mrz")
    front, back = (pg["values"] for pg in f["pages"])
    lines = back["mrz_lines"]
    assert _td1_is_valid(lines)
    day, month, year = front["date_of_birth"].split("/")
    assert lines[1][:6] == year[2:] + month + day
    assert lines[0][5:14].rstrip("<") == front["civil_id_number"]
    assert lines[1][15:18] == "OMN"
