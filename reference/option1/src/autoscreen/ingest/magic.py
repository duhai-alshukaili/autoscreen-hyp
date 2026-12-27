"""Detect a file's real format from its first bytes, not its extension."""

from __future__ import annotations

HEAD_BYTES = 1024

# Extension (lower-case, no dot) -> format name it should contain.
EXT_FORMATS: dict[str, str] = {
    "pdf": "pdf",
    "jpg": "jpeg",
    "jpeg": "jpeg",
    "png": "png",
    "docx": "zip",
    "xlsx": "zip",
}


def detect_format(head: bytes) -> str | None:
    """Return pdf, jpeg, png or zip, or None if the bytes are not recognized."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if b"%PDF-" in head[:HEAD_BYTES]:  # PDF readers accept junk before the header
        return "pdf"
    return None


def format_flags(ext: str, real_format: str | None) -> tuple[str, ...]:
    if real_format is None:
        return ("unknown_format",)
    if EXT_FORMATS.get(ext) != real_format:
        return ("format_mismatch",)
    return ()
