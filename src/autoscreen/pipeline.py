"""Stages 0 to 4 for one route: files, both readings, the cross-check, and the rules."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from autoscreen.announcement import Announcement
from autoscreen.ingest.pages import native_copy
from autoscreen.ingest.pipeline import run_stage0
from autoscreen.llm.client import OllamaClient
from autoscreen.models import (
    ApplicantCheck,
    Classification,
    Confidence,
    InventoryStatus,
    Issue,
    PageImage,
    PageReading,
    ReadingRole,
    ReadingRoute,
    RuleStatus,
)
from autoscreen.read.common import ReadingPrompts, failure_issue
from autoscreen.read.first import read_first
from autoscreen.read.second import read_second
from autoscreen.reference import Reference
from autoscreen.rules.engine import screen
from autoscreen.rules.tables import RuleTables
from autoscreen.settings import Settings
from autoscreen.verify.applicant import check_applicant
from autoscreen.verify.compare import PageInput


@dataclass(frozen=True)
class CheckRun:
    applicants: tuple[ApplicantCheck, ...]  # in the order of Stage 0
    issues: tuple[Issue, ...]  # about the run, not one applicant
    counts: dict[str, int]
    calls: dict[str, int]  # differs between a cold and a warm run, so it is not written to files
    images: dict[tuple[str, int], Path] = field(default_factory=dict)  # upright, by file and page
    texts: dict[tuple[str, int], str] = field(default_factory=dict)  # transcriptions, Arabic pages


def check_route(
    input_root: Path,
    register: Path,
    announcement: Announcement,
    ref: Reference,
    settings: Settings,
    prompts: ReadingPrompts,
    today: date,
    tables: RuleTables | None = None,  # None: stop after Stage 3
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
        checked = check_applicant(with_issues, inputs, needs, ref, settings, today)
        if tables is not None:
            verdict = screen(checked, announcement, tables)
            checked = checked.model_copy(update={"screening": verdict})
        done.append(checked)

    images = {(p.file_id, p.page): cache / p.png_paths.reader for p in pages}
    counts = _counts(done, len(failures))
    return CheckRun(tuple(done), stage0.issues, counts, calls, images, texts)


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
        **_verdicts(done),
    }


def _verdicts(done: list[ApplicantCheck]) -> dict[str, int]:
    screened = [a.screening for a in done if a.screening]
    if not screened:
        return {}
    kinds = Counter(s.classification for s in screened)
    rules = Counter(r.status for s in screened for r in s.rule_results)
    return {
        **{f"applicants {c.value}": kinds[c] for c in Classification},
        **{f"rule results {s.value}": rules[s] for s in RuleStatus},
    }
