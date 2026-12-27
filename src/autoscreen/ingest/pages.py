"""One file to upright page images in the cache.

Spec: docs/specs/00-pages-and-images.md, steps 0.4 to 0.6. The cache holds applicant data.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

import PIL
import pymupdf
from PIL import Image
from pydantic import ValidationError

from autoscreen.ingest.orient import detect, turn_upright
from autoscreen.ingest.render import FileProblem, PdfSource, Rendered, open_source
from autoscreen.models import AutoScreenModel, PageImage, PngPaths, SourceFile
from autoscreen.settings import Settings

__all__ = ["FileRender", "PdfSource", "native_copy", "render_file"]

log = logging.getLogger(__name__)

RENDER_VERSION = 1  # raise when a change to this package changes the pixels


@dataclass(frozen=True)
class FileRender:
    pages: tuple[PageImage, ...] = ()
    flags: tuple[str, ...] = ()  # about the whole file
    page_count: int | None = None  # in the file, including pages left out
    failed_pages: tuple[int, ...] = ()
    cache_hits: int = 0
    cache_misses: int = 0


class _FileRecord(AutoScreenModel):
    """Written last, so its presence means that every page of the file was handled."""

    flags: tuple[str, ...]
    page_count: int
    pages: tuple[int, ...]
    failed_pages: tuple[int, ...]


def _fingerprint(settings: Settings) -> str:
    """Everything besides the file itself that can change a page image."""
    parts = {
        "render": RENDER_VERSION,
        "pymupdf": pymupdf.__version__,
        "pillow": PIL.__version__,
        "reader_long_edge_px": settings.image.reader_long_edge_px,
        "transcriber_pixels": settings.image.transcriber_pixels,
        "small_source_px": settings.image.small_source_px,
        "orientation": settings.orientation.model_dump(),
        "pages": settings.pages.model_dump(),
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def _write(path: Path, data: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


def _save(img: Image.Image, path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    img.save(tmp, "PNG")
    os.replace(tmp, path)


def render_file(sf: SourceFile, path: Path, settings: Settings, cache_root: Path) -> FileRender:
    """Render every page of one canonical file, reusing finished pages from the cache."""
    folder = cache_root / "pages" / sf.sha256 / _fingerprint(settings)
    record = _load_record(folder)
    if record is not None:
        cached = [_load_page(folder, n, sf.file_id, cache_root) for n in record.pages]
        pages = tuple(p for p in cached if p is not None)
        if len(pages) == len(cached):
            return FileRender(
                pages, record.flags, record.page_count, record.failed_pages, cache_hits=len(pages)
            )
    try:
        source = open_source(path, sf.real_format)
    except FileProblem as problem:
        return FileRender(flags=(problem.flag,))

    folder.mkdir(parents=True, exist_ok=True)
    done: list[PageImage] = []
    failed: list[int] = []
    hits = 0
    with source:
        flags = set(source.flags)
        limit = settings.pages.max_pages_per_file
        if source.page_count > limit:
            flags.add("truncated")
        for number in range(1, min(source.page_count, limit) + 1):
            page = _load_page(folder, number, sf.file_id, cache_root)
            if page is not None:
                hits += 1
            else:
                try:
                    rendered = source.render(number, settings.image)
                except (RuntimeError, ValueError, OSError, ZeroDivisionError) as error:
                    log.warning("%s page %d: %s", sf.file_id, number, type(error).__name__)
                    failed.append(number)
                    flags.add("page_error")
                    continue
                page = _finish_page(sf.file_id, number, rendered, folder, settings, cache_root)
            done.append(page)
        record = _FileRecord(
            flags=tuple(sorted(flags)),
            page_count=source.page_count,
            pages=tuple(p.page for p in done),
            failed_pages=tuple(failed),
        )
    if "pdf_repaired" in record.flags and not done:
        return FileRender(flags=("unreadable",), page_count=record.page_count)
    _write(folder / "file.json", record.to_json())
    return FileRender(
        tuple(done), record.flags, record.page_count, record.failed_pages, hits, len(done) - hits
    )


def _finish_page(
    file_id: str,
    number: int,
    rendered: Rendered,
    folder: Path,
    settings: Settings,
    cache_root: Path,
) -> PageImage:
    """Turn the page upright, save both copies, then the record that marks it finished."""
    stem = f"p{number:03d}"
    unturned = folder / f"{stem}_unturned.png"
    _save(rendered.reader, unturned)
    try:
        osd = detect(unturned)
    finally:
        unturned.unlink(missing_ok=True)
    (reader, transcriber), angle, unsure = turn_upright(
        [rendered.reader, rendered.transcriber],
        osd,
        settings.orientation.tesseract_min_confidence,
    )
    paths = {"reader": folder / f"{stem}_reader.png", "transcriber": folder / f"{stem}_ocr.png"}
    _save(reader, paths["reader"])
    _save(transcriber, paths["transcriber"])
    keep_text = rendered.words >= settings.pages.text_layer_min_words
    page = PageImage(
        file_id=file_id,
        page=number,
        png_paths=PngPaths(**{k: p.relative_to(cache_root).as_posix() for k, p in paths.items()}),
        image_size=reader.size,
        source_size=rendered.source_size,
        rotation=angle,
        orientation_confidence=osd.confidence if osd else None,
        flags=tuple(sorted((*rendered.flags, *unsure))),
        text_layer=rendered.text if keep_text else "",
    )
    _write(folder / f"{stem}.json", page.to_json())
    return page


def native_copy(
    sf: SourceFile, path: Path, page: PageImage, settings: Settings, cache_root: Path
) -> bytes | None:
    """One page as an upright PNG at the scan's own size, for the transcriber's retry.

    None when there is no such size, or when the transcriber's copy already has it.
    """
    try:
        with open_source(path, sf.real_format) as source:
            img = source.render_native(page.page, settings.image.transcriber_retry_max_pixels)
    except (FileProblem, RuntimeError, ValueError, OSError) as error:
        log.warning("%s page %d: %s", sf.file_id, page.page, type(error).__name__)
        return None
    if img is None:
        return None
    if page.rotation:
        img = img.rotate(-page.rotation, expand=True)  # Pillow turns counterclockwise
    with Image.open(cache_root / page.png_paths.transcriber) as seen:
        if seen.size == img.size:
            return None
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _load_record(folder: Path) -> _FileRecord | None:
    try:
        return _FileRecord.model_validate_json((folder / "file.json").read_bytes())
    except (FileNotFoundError, ValidationError):
        return None


def _load_page(folder: Path, number: int, file_id: str, cache_root: Path) -> PageImage | None:
    try:
        page = PageImage.model_validate_json((folder / f"p{number:03d}.json").read_bytes())
    except (FileNotFoundError, ValidationError):
        return None
    if not all((cache_root / p).is_file() for p in page.png_paths.model_dump().values()):
        return None
    return page.model_copy(update={"file_id": file_id})  # the same bytes may be uploaded twice
