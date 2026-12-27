"""Walk <input>/<ROUTE>/<Applicant>/ and hash files."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from autoscreen.models import Route

log = logging.getLogger(__name__)

CHUNK = 1 << 20  # 1 MiB: large scans are never read into memory whole


@dataclass(frozen=True)
class FolderEntry:
    folder_name: str  # raw, as on disk
    path: Path
    files: tuple[Path, ...]  # sorted by relative path


@dataclass(frozen=True)
class WalkResult:
    folders: tuple[FolderEntry, ...]  # sorted by raw folder name
    skipped: tuple[str, ...]  # rel paths (posix) that are not applicant documents


def hash_file(path: Path, chunk_size: int = CHUNK) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk_size):
            h.update(block)
    return h.hexdigest()


def walk_route(input_root: Path, route: Route, skip_patterns: Sequence[str]) -> WalkResult:
    route_dir = input_root / route.value
    if not route_dir.is_dir():
        raise FileNotFoundError(f"route folder not found: {route.value}")

    def skip(p: Path) -> bool:
        return any(fnmatchcase(p.name, pat) for pat in skip_patterns)

    def rel(p: Path) -> str:
        return p.relative_to(input_root).as_posix()

    skipped: list[str] = []
    folders: list[FolderEntry] = []
    for entry in sorted(route_dir.iterdir(), key=lambda p: p.name):
        if entry.is_file():
            skipped.append(rel(entry))  # not inside an applicant folder
            continue
        if not entry.is_dir():
            continue
        files = []
        for f in sorted((p for p in entry.rglob("*") if p.is_file()), key=rel):
            if skip(f):
                skipped.append(rel(f))
            else:
                files.append(f)
        folders.append(FolderEntry(entry.name, entry, tuple(files)))
    for s in skipped:
        log.info("skipped non-applicant file: %s", s)  # route-level files carry no personal data
    return WalkResult(tuple(folders), tuple(sorted(skipped)))
