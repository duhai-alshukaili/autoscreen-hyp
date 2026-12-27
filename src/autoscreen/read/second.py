"""Stage 2: the second reading, blind. Spec: docs/specs/02-second-reading.md.

Nothing found by the first reader may reach this module, so it takes only page images. Do not add
a parameter for an earlier value, a transcription, a page type, an upload slot or a file name.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from autoscreen.llm.client import OllamaClient
from autoscreen.llm.prompts import Prompt
from autoscreen.models import PageImage, PageReading, PageValues, ReadingRole, ReadingRoute
from autoscreen.read.common import FieldsResult, PageFailure, failures_of, make_reading

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SecondReadings:
    readings: tuple[PageReading, ...]  # one for every page, in page order
    failures: tuple[PageFailure, ...]


def read_second(
    client: OllamaClient,
    pages: Sequence[PageImage],
    cache_root: Path,
    model: str,
    image_prompt: Prompt,
) -> SecondReadings:
    """Read the image of every page, also where there is stored text or a transcription."""
    results: list[tuple[PageImage, ReadingRole, FieldsResult]] = []
    for n, page in enumerate(pages, start=1):
        log.info("second reading: page %d of %d", n, len(pages))
        png = (cache_root / page.png_paths.reader).read_bytes()
        got = client.read_fields(image_prompt, PageValues, png, model=model)
        results.append((page, ReadingRole.SECOND, got))
    return SecondReadings(
        readings=tuple(
            make_reading(page, role, ReadingRoute.IMAGE, got) for page, role, got in results
        ),
        failures=failures_of(results),
    )
