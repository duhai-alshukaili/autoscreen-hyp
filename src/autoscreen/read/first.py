"""Stage 1: the first reading, with the Arabic route. Spec: docs/specs/01-first-reading.md.

The work runs in rounds, one model at a time, because the GPU holds only one.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from autoscreen.llm.client import OllamaClient
from autoscreen.llm.prompts import with_page_text
from autoscreen.models import (
    FailureKind,
    FieldsRead,
    ModelCall,
    PageImage,
    PageReading,
    PageValues,
    ReadFailure,
    ReadingRole,
    ReadingRoute,
    TextRead,
    Transcription,
)
from autoscreen.read.arabic import is_looping, takes_arabic_route
from autoscreen.read.common import (
    FieldsResult,
    PageFailure,
    ReadingPrompts,
    failures_of,
    make_reading,
)
from autoscreen.settings import Settings

log = logging.getLogger(__name__)

NATIVE_RETRY = "native_size_retry"

# Draws one page at its own size, or None when that is the size the transcriber already saw.
NativeCopy = Callable[[PageImage], bytes | None]


@dataclass(frozen=True)
class FirstReadings:
    readings: tuple[PageReading, ...]  # in page order; on Arabic pages also image_reading_1
    transcriptions: tuple[Transcription, ...]
    failures: tuple[PageFailure, ...]


@dataclass(frozen=True)
class _Written:
    """One page after the transcriber: its text, or why there is none."""

    text: str | None
    failure: ReadFailure | None
    calls: tuple[ModelCall, ...]
    flags: tuple[str, ...]


def read_first(
    client: OllamaClient,
    pages: Sequence[PageImage],
    cache_root: Path,
    settings: Settings,
    prompts: ReadingPrompts,
    native_copy: NativeCopy,
) -> FirstReadings:
    models = settings.models

    images: list[FieldsResult] = []
    for n, page in enumerate(pages, start=1):
        log.info("first reading: page %d of %d", n, len(pages))
        if page.text_layer:
            prompt, png = with_page_text(prompts.text, page.text_layer), None
        else:
            prompt, png = prompts.image, (cache_root / page.png_paths.reader).read_bytes()
        images.append(client.read_fields(prompt, PageValues, png, model=models.first_reader))

    arabic = [
        i
        for i, (page, got) in enumerate(zip(pages, images, strict=True))
        if isinstance(got, FieldsRead)
        and takes_arabic_route(page, got.values, settings.arabic_route.trigger_fields)
    ]
    written: dict[int, _Written] = {}
    for n, i in enumerate(arabic, start=1):
        log.info("transcription: page %d of %d", n, len(arabic))
        png = (cache_root / pages[i].png_paths.transcriber).read_bytes()
        repeats = settings.arabic_route.loop_repeats
        written[i] = _transcribe(client, prompts, png, partial(native_copy, pages[i]), repeats)

    picked: dict[int, FieldsResult] = {}
    for n, i in enumerate(arabic, start=1):
        log.info("fields from transcription: page %d of %d", n, len(arabic))
        text, failure = written[i].text, written[i].failure
        if text is not None:
            picked[i] = client.read_fields(
                with_page_text(prompts.text, text), PageValues, model=models.arabic_field_reader
            )
        elif failure is not None:
            picked[i] = failure.model_copy(update={"calls": ()})  # listed with the transcription

    readings: list[PageReading] = []
    results: list[tuple[PageImage, ReadingRole, FieldsResult]] = []
    for i, page in enumerate(pages):
        if i in picked:
            results.append((page, ReadingRole.FIRST, picked[i]))
            readings += [
                make_reading(
                    page, ReadingRole.FIRST, ReadingRoute.ARABIC, picked[i], written[i].calls
                ),
                make_reading(page, ReadingRole.IMAGE_READING_1, ReadingRoute.IMAGE, images[i]),
            ]
        else:
            route = ReadingRoute.TEXT_LAYER if page.text_layer else ReadingRoute.IMAGE
            results.append((page, ReadingRole.FIRST, images[i]))
            readings.append(make_reading(page, ReadingRole.FIRST, route, images[i]))
    return FirstReadings(
        readings=tuple(readings),
        transcriptions=tuple(
            Transcription(
                file_id=pages[i].file_id,
                page=pages[i].page,
                model=models.arabic_transcriber,
                text=done.text,
                flags=done.flags,
                seconds=round(sum(c.seconds for c in done.calls), 3),
            )
            for i, done in written.items()
            if done.text is not None
        ),
        failures=failures_of(results),
    )


def _transcribe(
    client: OllamaClient,
    prompts: ReadingPrompts,
    png: bytes,
    native: Callable[[], bytes | None],
    repeats: int,
) -> _Written:
    got = _checked(client.read_text(png, prompts.transcribe), repeats)
    calls = got.calls
    flags: tuple[str, ...] = ()
    # The client has already repeated a request that ended in a model error.
    if isinstance(got, ReadFailure) and got.kind is not FailureKind.MODEL_ERROR:
        again = native()
        if again is not None:
            got = _checked(client.read_text(again, prompts.transcribe), repeats)
            calls, flags = (*calls, *got.calls), (NATIVE_RETRY,)
    if isinstance(got, ReadFailure):
        return _Written(None, got, calls, flags)
    return _Written(got.text, None, calls, flags)


def _checked(got: TextRead | ReadFailure, repeats: int) -> TextRead | ReadFailure:
    if isinstance(got, TextRead) and is_looping(got.text, repeats):
        return ReadFailure(
            kind=FailureKind.CUT_OFF, detail="the transcription repeats itself", calls=got.calls
        )
    return got
