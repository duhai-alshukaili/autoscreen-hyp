"""Exact-duplicate detection by SHA-256."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from autoscreen.models import SourceFile


def mark_duplicates(files: Sequence[SourceFile]) -> tuple[SourceFile, ...]:
    """Within one applicant: the first file by sorted path is canonical; later copies get
    ``duplicate_of``. Every copy keeps its own slot label. Returns files sorted by path."""
    canonical: dict[str, str] = {}
    out = []
    for f in sorted(files, key=lambda f: f.rel_path):
        first = canonical.setdefault(f.sha256, f.file_id)
        out.append(f if first == f.file_id else f.model_copy(update={"duplicate_of": first}))
    return tuple(out)


def shared_across_applicants(
    files_by_applicant: Mapping[str, Sequence[SourceFile]],
) -> dict[str, tuple[str, ...]]:
    """Hashes that occur in more than one applicant's folder -> sorted applicant ids."""
    owners: dict[str, set[str]] = {}
    for applicant_id, files in files_by_applicant.items():
        for f in files:
            owners.setdefault(f.sha256, set()).add(applicant_id)
    return {sha: tuple(sorted(ids)) for sha, ids in sorted(owners.items()) if len(ids) > 1}
