"""Stages 0 to 3 for one route: files, both readings, and the cross-check of each applicant."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from autoscreen.announcement import Announcement
from autoscreen.ingest.pages import native_copy
from autoscreen.ingest.pipeline import run_stage0
from autoscreen.llm.client import OllamaClient
from autoscreen.models import (
    ApplicantCheck,
    Confidence,
    InventoryStatus,
    Issue,
    PageImage,
    PageReading,
    ReadingRole,
    ReadingRoute,
)
from autoscreen.read.common import ReadingPrompts, failure_issue
from autoscreen.read.first import read_first
from autoscreen.read.second import read_second
from autoscreen.reference import Reference
from autoscreen.settings import Settings
from autoscreen.verify.applicant import check_applicant
from autoscreen.verify.compare import PageInput


@dataclass(frozen=True)
class CheckRun:
    applicants: tuple[ApplicantCheck, ...]  # in the order of Stage 0
    issues: tuple[Issue, ...]  # about the run, not one applicant
    counts: dict[str, int]
    calls: dict[str, int]  # differs between a cold and a warm run, so it is not written to files


def check_route(
    input_root: Path,
    register: Path,
    announcement: Announcement,
    ref: Reference,
    settings: Settings,
    prompts: ReadingPrompts,
    today: date,
) -> CheckRun:
    cache = Path(settings.paths.cache)
    with OllamaClient(settings, cache) as client:  # first: refuse a bad server at once
        stage0 = run_stage0(input_root, announcement.route, register, settings, cache).result
        files = {f.file_id: f for a in stage0.applicants for f in a.files}
        pages = [
            p for a in stage0.applicants for f in a.files for p in _of(stage0.pages, f.file_id)
        ]

        def native(page: PageImage) -> bytes | None:
            source = files[page.file_id]
            return native_copy(source, input_root / source.rel_path, page, settings, cache)

        first = read_first(client, pages, cache, settings, prompts, native)
        second = read_second(client, pages, cache, settings.models.second_reader, prompts.image)
        calls = {"model calls": client.model_calls, "answers from the cache": client.cache_hits}

    read: dict[tuple[str, int], dict[ReadingRole, PageReading]] = {}
    for reading in (*first.readings, *second.readings):
        read.setdefault((reading.file_id, reading.page), {})[reading.role] = reading
    texts = {(t.file_id, t.page): t.text for t in first.transcriptions}

    def page_input(page: PageImage) -> PageInput:
        roles = read[page.file_id, page.page]
        one = roles[ReadingRole.FIRST]
        text = {
            ReadingRoute.TEXT_LAYER: page.text_layer,
            ReadingRoute.ARABIC: texts.get((page.file_id, page.page)),
        }.get(one.route)
        return PageInput(
            file_id=page.file_id,
            doc_id="",  # set once the documents are known
            page=page.page,
            first=one,
            second=roles[ReadingRole.SECOND],
            third=roles.get(ReadingRole.IMAGE_READING_1),
            source_text=text,
            flags=page.flags,
        )

    failures = (*first.failures, *second.failures)
    done = []
    for applicant in stage0.applicants:
        own = {f.file_id for f in applicant.files}
        lost = [failure_issue(f, applicant.applicant_id) for f in failures if f.file_id in own]
        inputs = {fid: [page_input(p) for p in _of(stage0.pages, fid)] for fid in sorted(own)}
        with_issues = applicant.model_copy(update={"issues": (*applicant.issues, *lost)})
        needs = announcement.required_documents
        done.append(check_applicant(with_issues, inputs, needs, ref, settings, today))

    return CheckRun(tuple(done), stage0.issues, _counts(done, len(failures)), calls)


def _of(pages: dict[str, tuple[PageImage, ...]], file_id: str) -> tuple[PageImage, ...]:
    return pages.get(file_id, ())


def _counts(done: list[ApplicantCheck], failures: int) -> dict[str, int]:
    level = Counter(v.confidence for a in done for v in a.values)
    status = Counter(s for a in done for s in a.inventory.required.values())
    return {
        "applicants": len(done),
        "files": sum(len(a.applicant.files) for a in done),
        "pages": sum(len(a.pages) for a in done),
        "readings of a page that failed": failures,
        "documents": sum(len(a.documents) for a in done),
        **{f"values with confidence {c.value}": level[c] for c in Confidence},
        **{f"required documents {s.value}": status[s] for s in InventoryStatus},
        "conflicts between documents": sum(len(a.facts.conflicts) for a in done),
        "issues": sum(len(a.issues) for a in done),
    }
