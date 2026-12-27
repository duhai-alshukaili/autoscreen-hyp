"""Stages 0 to 2 over loose files, for ``autoscreen read``. Spec: docs/specs/06-evaluation.md."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from autoscreen.ingest.loose import collect
from autoscreen.ingest.pages import native_copy
from autoscreen.llm.client import OllamaClient
from autoscreen.models import PageImage, PageReading, ReadingRole, ReadingRoute
from autoscreen.read.common import ReadingPrompts
from autoscreen.read.first import read_first
from autoscreen.read.second import read_second
from autoscreen.read.table import READ_FAILED, Row, rows_of
from autoscreen.settings import Settings

# File flags that say something about how far the rows of a file can be trusted.
_FILE_FLAGS = {
    *("truncated", "pdf_repaired", "page_error"),
    *("unreadable", "encrypted", "unsupported_format"),
}


@dataclass(frozen=True)
class ReadRun:
    rows: tuple[Row, ...]
    counts: dict[str, int]


def read_files(
    inputs: Sequence[Path],
    settings: Settings,
    cache_root: Path,
    prompts: ReadingPrompts,
    only_arabic: bool = False,
) -> ReadRun:
    with OllamaClient(settings, cache_root) as client:  # first: refuse a bad server at once
        loose = collect(inputs, settings, cache_root)
        files = {f.source.file_id: f for f in loose.files}
        pages = [p for f in loose.files for p in f.render.pages]

        def native(page: PageImage) -> bytes | None:
            f = files[page.file_id]
            return native_copy(f.source, f.path, page, settings, cache_root)

        first = read_first(client, pages, cache_root, settings, prompts, native)
        arabic = {(r.file_id, r.page) for r in first.readings if r.route is ReadingRoute.ARABIC}
        wanted = [p for p in pages if not only_arabic or (p.file_id, p.page) in arabic]
        second = read_second(
            client, wanted, cache_root, settings.models.second_reader, prompts.image
        )
        calls, hits = client.model_calls, client.cache_hits

    why = {
        (f.file_id, f.page, f.role): f.failure.kind.value
        for f in (*first.failures, *second.failures)
    }
    readings: dict[tuple[str, int], list[PageReading]] = {}
    for reading in (*first.readings, *second.readings):
        readings.setdefault((reading.file_id, reading.page), []).append(reading)

    rows: list[Row] = []
    lost = 0
    for f in loose.files:
        name = f.source.rel_path
        about_file = set(f.source.flags) & _FILE_FLAGS
        if f.source.duplicate_of is not None:
            about_file.add("duplicate")
        by_page = {p.page: p for p in f.render.pages}
        for number in sorted({*by_page, *f.render.failed_pages}):
            page = by_page.get(number)
            if page is None:
                lost += 1
                if not only_arabic:
                    rows += _lost(name, number, about_file)
            elif page in wanted:
                for reading in readings[page.file_id, number]:
                    failed = why.get((page.file_id, number, reading.role))
                    flags = {*page.flags, *about_file, *([failed] if failed else [])}
                    rows += rows_of(name, reading, flags)
        if not by_page and not f.render.failed_pages:
            lost += 1
            if not only_arabic:
                rows += _lost(name, 1, about_file)
    counts = {
        "files": len(loose.files),
        "files skipped": loose.skipped,
        "pages": len(pages),
        "pages with stored text": sum(1 for p in pages if p.text_layer),
        "pages on the Arabic route": len(arabic),
        "first readings failed": len(first.failures),
        "second readings failed": len(second.failures),
        "files or pages that could not be opened": lost,
        "model calls": calls,
        "answers from the cache": hits,
    }
    return ReadRun(tuple(rows), counts)


def _lost(file: str, page: int, flags: set[str]) -> list[Row]:
    """A page without a picture was read by nobody. That is a failed read, not an empty page."""
    joined = " ".join(sorted(flags))
    return [
        Row(file, page, role.value, ReadingRoute.IMAGE.value, READ_FAILED, "", "", "", joined)
        for role in (ReadingRole.FIRST, ReadingRole.SECOND)
    ]
