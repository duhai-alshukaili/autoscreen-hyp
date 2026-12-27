"""Files to pages without a route or a register, for ``autoscreen read``.

Spec: docs/specs/06-evaluation.md. The full pipeline uses ``pipeline.run_stage0`` instead.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from autoscreen.ingest.dedup import mark_duplicates
from autoscreen.ingest.files import make_source_file
from autoscreen.ingest.pages import FileRender, render_file
from autoscreen.models import SourceFile
from autoscreen.settings import Settings

log = logging.getLogger(__name__)


class InputProblem(ValueError):
    """The given files cannot be used at all."""


@dataclass(frozen=True)
class LooseFile:
    source: SourceFile
    path: Path
    render: FileRender


@dataclass(frozen=True)
class LooseFiles:
    files: tuple[LooseFile, ...]  # sorted by path; copies are kept, each with its own pages
    skipped: int


def collect(inputs: Sequence[Path], settings: Settings, cache_root: Path) -> LooseFiles:
    """Every document under ``inputs``, which may be folders (searched at any depth) or files."""
    roots = [p.absolute() for p in inputs]
    if not all(p.exists() for p in roots):
        raise InputProblem("an --input path does not exist")
    # One common root, so that two files never share a relative path and so an id.
    base = Path(os.path.commonpath([p if p.is_dir() else p.parent for p in roots]))
    found = {f for p in roots for f in (p.rglob("*") if p.is_dir() else [p]) if f.is_file()}
    keep = [
        f for f in found if not any(fnmatchcase(f.name, s) for s in settings.ingest.skip_patterns)
    ]
    by_rel = {f.relative_to(base).as_posix(): f for f in keep}
    slots = settings.ingest.slot_labels
    sources = mark_duplicates(
        [make_source_file(f, base, f.parent.name, slots) for f in by_rel.values()]
    )
    files = []
    for n, source in enumerate(sources, start=1):
        log.info("page images: file %d of %d", n, len(sources))
        path = by_rel[source.rel_path]
        done = render_file(source, path, settings, cache_root)
        flags = tuple(sorted({*source.flags, *done.flags}))
        files.append(LooseFile(source.model_copy(update={"flags": flags}), path, done))
    return LooseFiles(tuple(files), len(found) - len(keep))
