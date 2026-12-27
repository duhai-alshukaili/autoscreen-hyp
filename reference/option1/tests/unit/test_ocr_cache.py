from pathlib import Path

from autoscreen.models import PageText, TextSource
from autoscreen.ocr.cache import OcrCache, compute_fingerprint

SHA = "ab" * 32


def page(n: int = 1) -> PageText:
    return PageText(file_id="F1", page=n, source=TextSource.OCR, raw_text="x", norm_text="x")


def test_round_trip_and_layout(tmp_path: Path) -> None:
    cache = OcrCache(tmp_path, "fp1")
    assert cache.get(SHA, 1) is None
    cache.put(SHA, 1, page())
    assert cache.get(SHA, 1) == page()
    assert (tmp_path / "ocr" / SHA / "1.json").is_file()


def test_fingerprint_change_invalidates(tmp_path: Path) -> None:
    OcrCache(tmp_path, "fp1").put(SHA, 1, page())
    assert OcrCache(tmp_path, "fp2").get(SHA, 1) is None


def test_corrupt_entry_is_a_miss(tmp_path: Path) -> None:
    cache = OcrCache(tmp_path, "fp1")
    cache.put(SHA, 1, page())
    (tmp_path / "ocr" / SHA / "1.json").write_text("{not json", encoding="utf-8")
    assert cache.get(SHA, 1) is None


def test_cached_page_takes_the_requesting_file_id(tmp_path: Path) -> None:
    """The cache is keyed by content, so a same-bytes file elsewhere reuses it."""
    cache = OcrCache(tmp_path, "fp1")
    cache.put(SHA, 1, page())
    got = cache.get(SHA, 1, file_id="F9")
    assert got is not None and got.file_id == "F9"


def test_fingerprint_depends_on_each_input() -> None:
    base = dict(
        tesseract_version="5.3.4",
        languages=("ara", "eng", "osd"),
        dpi=300,
        preprocess={"deskew": False, "adaptive_threshold": False},
        extra={"psm": 3},
    )
    fp = compute_fingerprint(**base)  # type: ignore[arg-type]
    assert fp == compute_fingerprint(**base)  # type: ignore[arg-type]
    for key, value in [
        ("tesseract_version", "5.4.0"),
        ("languages", ("eng", "osd")),
        ("dpi", 200),
        ("preprocess", {"deskew": True, "adaptive_threshold": False}),
        ("extra", {"psm": 6}),
    ]:
        assert compute_fingerprint(**{**base, key: value}) != fp  # type: ignore[arg-type]
