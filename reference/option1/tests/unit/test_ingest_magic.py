import pytest

from autoscreen.ingest.magic import detect_format, format_flags


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (b"%PDF-1.7\n%...", "pdf"),
        (b"\xef\xbb\xbf\n%PDF-1.4", "pdf"),  # junk before the header, within 1024 bytes
        (b"\xff\xd8\xff\xe0\x00\x10JFIF", "jpeg"),
        (b"\x89PNG\r\n\x1a\n\x00\x00", "png"),
        (b"PK\x03\x04\x14\x00", "zip"),
        (b"\x0bsynthetic lock file\x00", None),
        (b"", None),
    ],
)
def test_detect_format(head: bytes, expected: str | None) -> None:
    assert detect_format(head) == expected


@pytest.mark.parametrize(
    ("ext", "real", "flags"),
    [
        ("pdf", "pdf", ()),
        ("jpg", "jpeg", ()),
        ("jpeg", "jpeg", ()),
        ("png", "png", ()),
        ("jpg", "png", ("format_mismatch",)),
        ("pdf", "jpeg", ("format_mismatch",)),
        ("docx", "zip", ()),
        ("pdf", None, ("unknown_format",)),
        ("xyz", "pdf", ("format_mismatch",)),
    ],
)
def test_format_flags(ext: str, real: str | None, flags: tuple[str, ...]) -> None:
    assert format_flags(ext, real) == flags
