"""Build a SourceFile record for one uploaded file."""

from __future__ import annotations

import hashlib
from collections.abc import Collection
from pathlib import Path

from autoscreen.ingest.filenames import parse_file_name
from autoscreen.ingest.magic import HEAD_BYTES, detect_format, format_flags
from autoscreen.ingest.names import normalize_folder_name
from autoscreen.ingest.walk import hash_file
from autoscreen.models import SourceFile


def file_id_for(rel_path: str) -> str:
    """Stable id: 'F' + first 12 hex chars of SHA-256 of the posix relative path."""
    return "F" + hashlib.sha256(rel_path.encode("utf-8")).hexdigest()[:12]


def make_source_file(
    path: Path, input_root: Path, applicant_folder: str, slot_labels: Collection[str]
) -> SourceFile:
    rel_path = path.relative_to(input_root).as_posix()
    with path.open("rb") as fh:
        head = fh.read(HEAD_BYTES)
    real_format = detect_format(head)
    ext = path.suffix.lower().lstrip(".")
    parsed = parse_file_name(path.name, slot_labels)
    return SourceFile(
        file_id=file_id_for(rel_path),
        applicant_folder=normalize_folder_name(applicant_folder),
        rel_path=rel_path,
        sha256=hash_file(path),
        size=path.stat().st_size,
        ext=ext,
        real_format=real_format,
        application_number=parsed.application_number,
        slot_label=parsed.slot_label,
        upload_uuid=parsed.upload_uuid,
        original_name=parsed.original_name,
        flags=parsed.flags + format_flags(ext, real_format),
    )
