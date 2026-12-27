import hashlib
from pathlib import Path

import pytest

from autoscreen.ingest.walk import hash_file, walk_route
from autoscreen.models import Route

U = "3039ff9c-a9c8-5fec-a2d5-593e6c0e0a11"


def _tree(root: Path) -> None:
    lp = root / "LECTURER_PREP"
    (lp / "B Person").mkdir(parents=True)
    (lp / "A  Person").mkdir(parents=True)
    (lp / "~$announcement.docx").write_bytes(b"lock")
    (lp / "Announcement.docx").write_bytes(b"PK\x03\x04")
    (lp / "A  Person" / f"900001_{U}b.pdf").write_bytes(b"%PDF-1.4 b")
    (lp / "A  Person" / f"900001_IELTS{U}a.pdf").write_bytes(b"%PDF-1.4 a")
    (lp / "A  Person" / "~$cv.docx").write_bytes(b"lock")
    (lp / "B Person" / f"900002_{U}c.jpg").write_bytes(b"\xff\xd8\xff")


def test_walk_sorted_and_skips(tmp_path: Path) -> None:
    _tree(tmp_path)
    res = walk_route(tmp_path, Route.LECTURER_PREP, skip_patterns=("~$*",))
    assert [f.folder_name for f in res.folders] == ["A  Person", "B Person"]
    # Sorted by code point: digits sort before letters.
    assert [p.name for p in res.folders[0].files] == [f"900001_{U}b.pdf", f"900001_IELTS{U}a.pdf"]
    assert res.skipped == (
        "LECTURER_PREP/A  Person/~$cv.docx",
        "LECTURER_PREP/Announcement.docx",
        "LECTURER_PREP/~$announcement.docx",
    )


def test_missing_route_folder(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        walk_route(tmp_path, Route.INTERNAL_REPLACEMENT, skip_patterns=())


def test_hash_file_streams_in_chunks(tmp_path: Path) -> None:
    data = bytes(range(256)) * 1000
    p = tmp_path / "x.bin"
    p.write_bytes(data)
    assert hash_file(p, chunk_size=1000) == hashlib.sha256(data).hexdigest()
