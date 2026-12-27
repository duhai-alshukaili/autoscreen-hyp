"""Text extraction on the synthetic fixtures (spec 00, Tests: last bullet)."""

from pathlib import Path

import pymupdf
import pytest

from autoscreen.ingest.files import make_source_file
from autoscreen.models import TextSource
from autoscreen.ocr.cache import OcrCache
from autoscreen.ocr.engine import OcrEngine
from autoscreen.ocr.extract import FileExtraction, extract_file
from autoscreen.settings import Settings
from tests.conftest import APPLICANTS, fixture_file

pytestmark = pytest.mark.ocr


@pytest.fixture(scope="module")
def engine(settings: Settings) -> OcrEngine:
    return OcrEngine.from_settings(settings.ocr)


def run(
    path: Path, settings: Settings, engine: OcrEngine, cache_dir: Path, **overrides: int
) -> FileExtraction:
    sf = make_source_file(path, APPLICANTS, path.parent.name, settings.ingest.slot_labels)
    ingest = settings.ingest.model_copy(update=overrides)
    cache = OcrCache(cache_dir, engine.fingerprint(settings))
    return extract_file(sf, path, ingest, settings.ocr, engine, cache)


def test_text_layer_pdf(settings: Settings, engine: OcrEngine, ocr_cache_dir: Path) -> None:
    res = run(fixture_file("LECTURER_PREP", "Hamad", "CV.pdf"), settings, engine, ocr_cache_dir)
    assert len(res.pages) == 1
    p = res.pages[0]
    assert p.source is TextSource.TEXT_LAYER
    assert len(p.words) >= settings.ingest.min_text_layer_words
    assert "Curriculum Vitae" in p.raw_text
    assert p.mean_conf is None
    assert "Latn" in p.scripts


def test_scanned_pdf(settings: Settings, engine: OcrEngine, ocr_cache_dir: Path) -> None:
    path = fixture_file("LECTURER_PREP", "Hamad", "transcript.pdf")
    res = run(path, settings, engine, ocr_cache_dir)
    assert [p.page for p in res.pages] == [1, 2]
    assert all(p.source is TextSource.OCR for p in res.pages)
    last = res.pages[1]
    assert "CGPA" in last.norm_text and "3.42" in last.norm_text
    assert last.mean_conf is not None and last.mean_conf >= settings.ocr.ocr_min_confidence
    assert last.image_size is not None and last.words


def test_rotated_phone_photo_exif(
    settings: Settings, engine: OcrEngine, ocr_cache_dir: Path
) -> None:
    res = run(fixture_file("LECTURER_PREP", "Maryam", "ID.JPG"), settings, engine, ocr_cache_dir)
    p = res.pages[0]
    assert "exif_transposed" in p.flags
    assert "99000102" in p.norm_text
    assert "IDENTITY" in p.norm_text.upper()


def test_upside_down_photo_without_exif(
    settings: Settings, engine: OcrEngine, ocr_cache_dir: Path
) -> None:
    res = run(
        fixture_file("LECTURER_PREP", "Maryam", "certificate.jpg"), settings, engine, ocr_cache_dir
    )
    p = res.pages[0]
    assert p.rotation == 180
    assert "Northbay" in p.norm_text


def test_arabic_certificate_image(
    settings: Settings, engine: OcrEngine, ocr_cache_dir: Path
) -> None:
    res = run(fixture_file("LECTURER_PREP", "Aisha", ".png"), settings, engine, ocr_cache_dir)
    p = res.pages[0]
    assert p.source is TextSource.OCR
    assert "Arab" in p.scripts
    assert "البكالوريوس" in p.raw_text
    assert "\u200e" not in p.norm_text and "\u200f" not in p.norm_text


def test_corrupt_pdf_is_unreadable(
    settings: Settings, engine: OcrEngine, ocr_cache_dir: Path
) -> None:
    path = fixture_file("INTERNAL_REPLACEMENT", "Huda", "MA_certificate.pdf")
    res = run(path, settings, engine, ocr_cache_dir)
    assert res.pages == ()
    assert "unreadable" in res.flags


def test_truncation_recorded(
    tmp_path: Path, settings: Settings, engine: OcrEngine, ocr_cache_dir: Path
) -> None:
    folder = tmp_path / "LECTURER_PREP" / "X"
    folder.mkdir(parents=True)
    doc = pymupdf.open()
    for i in range(3):
        page = doc.new_page()
        page.insert_text((72, 72), " ".join(f"word{i}_{j}" for j in range(30)), fontsize=8)
    path = folder / "900001_3039ff9c-a9c8-5fec-a2d5-593e6c0e0a11long.pdf"
    doc.save(path)
    sf = make_source_file(path, tmp_path, "X", settings.ingest.slot_labels)
    ingest = settings.ingest.model_copy(update={"max_pages_per_file": 2})
    cache = OcrCache(ocr_cache_dir, engine.fingerprint(settings))
    res = extract_file(sf, path, ingest, settings.ocr, engine, cache)
    assert [p.page for p in res.pages] == [1, 2]
    assert "truncated" in res.flags
    assert res.page_count == 3


def test_unsupported_format(tmp_path: Path, settings: Settings, engine: OcrEngine) -> None:
    folder = tmp_path / "LECTURER_PREP" / "X"
    folder.mkdir(parents=True)
    path = folder / "notes.docx"
    path.write_bytes(b"PK\x03\x04 not really a docx")
    sf = make_source_file(path, tmp_path, "X", settings.ingest.slot_labels)
    res = extract_file(
        sf, path, settings.ingest, settings.ocr, engine, OcrCache(tmp_path / "c", "fp")
    )
    assert res.pages == () and "unsupported_format" in res.flags


def test_cache_hit_returns_identical_pages(
    tmp_path: Path, settings: Settings, engine: OcrEngine
) -> None:
    path = fixture_file("LECTURER_PREP", "Hamad", "IELTS.PDF")
    first = run(path, settings, engine, tmp_path)
    second = run(path, settings, engine, tmp_path)
    assert first.cache_misses == 1 and first.cache_hits == 0
    assert second.cache_hits == 1 and second.cache_misses == 0
    assert first.pages == second.pages


def test_ocr_is_deterministic_without_cache(
    tmp_path: Path, settings: Settings, engine: OcrEngine
) -> None:
    path = fixture_file("LECTURER_PREP", "Hamad", "IELTS.PDF")
    a = run(path, settings, engine, tmp_path / "a")
    b = run(path, settings, engine, tmp_path / "b")
    assert a.pages[0].to_json() == b.pages[0].to_json()


def test_missing_language_fails_fast(settings: Settings) -> None:
    from autoscreen.ocr.engine import OcrLanguageError

    ocr = settings.ocr.model_copy(update={"languages": "eng+xyz"})
    with pytest.raises(OcrLanguageError, match="xyz"):
        OcrEngine.from_settings(ocr)
    lenient = ocr.model_copy(update={"require_all_languages": False})
    assert OcrEngine.from_settings(lenient).lang == "eng"
