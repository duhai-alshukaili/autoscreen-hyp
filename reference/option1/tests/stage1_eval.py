"""Compare Stage 1 output with tests/fixtures/labels.yaml (shared by tests and the report script).

Synthetic fixtures only: every name and number in them is invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from autoscreen.announcement import find_announcement
from autoscreen.classify.lexicon import load_lexicon
from autoscreen.classify.pipeline import run_stage1
from autoscreen.ingest.pipeline import run_stage0
from autoscreen.models import IngestResult, Route, SourceFile, Stage1Result
from autoscreen.settings import Settings
from tests.conftest import APPLICANTS, FIXTURES, REPO_ROOT

LABELS: dict[str, Any] = yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))
ROUTES = (Route.LECTURER_PREP, Route.INTERNAL_REPLACEMENT)


@dataclass(frozen=True)
class RouteRun:
    ingest: IngestResult
    stage1: Stage1Result


def run_route(route: Route, settings: Settings, cache_dir: Path) -> RouteRun:
    ingest = run_stage0(APPLICANTS, route, FIXTURES / "applicants.xlsx", settings, cache_dir).result
    lexicon = load_lexicon(REPO_ROOT / settings.paths.doc_type_lexicon)
    announcement = find_announcement(route, REPO_ROOT / settings.paths.announcements_dir)
    return RouteRun(ingest, run_stage1(ingest, announcement, lexicon, settings))


def label_files(route: Route) -> list[tuple[str, dict[str, Any]]]:
    """(application number, label file entry) for every labelled file of the route."""
    return [
        (a["application_number"], f)
        for a in LABELS["applicants"]
        if a["route"] == route.value
        for f in a["files"]
    ]


def source_file(run: RouteRun, name: str) -> SourceFile:
    return next(
        f for a in run.ingest.applicants for f in a.files if f.rel_path.rsplit("/", 1)[-1] == name
    )


@dataclass(frozen=True)
class PagePair:
    file: str
    page: int
    label: str
    detected: str  # page-level classification; "-" when the file has no pages (dup/unreadable)


@dataclass(frozen=True)
class DocPair:
    file: str
    pages: tuple[int, ...]
    label: str
    detected: str  # type of the document with exactly these pages; "SPLIT_DIFFERS" if none
    flags: tuple[str, ...]


def page_pairs(run: RouteRun, route: Route) -> list[PagePair]:
    by_key = {(p.file_id, p.page): p for p in run.stage1.pages}
    out = []
    for _, lf in label_files(route):
        sf = source_file(run, lf["file"])
        for seg in lf["segments"]:
            for pg in seg["pages"]:
                pc = by_key.get((sf.file_id, pg))
                out.append(PagePair(lf["file"], pg, seg["doc_type"],
                                    pc.doc_type.value if pc else "-"))  # fmt: skip
    return out


def doc_pairs(run: RouteRun, route: Route) -> list[DocPair]:
    out = []
    for _, lf in label_files(route):
        sf = source_file(run, lf["file"])
        docs = [d for d in run.stage1.documents if d.file_id == sf.file_id]
        for seg in lf["segments"]:
            pages = tuple(seg["pages"])
            match = [d for d in docs if d.pages == pages or (not d.pages and len(docs) == 1)]
            got = match[0].doc_type.value if match else "SPLIT_DIFFERS"
            flags = match[0].flags if match else ()
            out.append(DocPair(lf["file"], pages, seg["doc_type"], got, flags))
    return out
