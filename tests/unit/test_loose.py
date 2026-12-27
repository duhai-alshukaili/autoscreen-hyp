from pathlib import Path

import pytest
from PIL import Image

from autoscreen.ingest import pages as pages_mod
from autoscreen.ingest.loose import InputProblem, collect
from autoscreen.ingest.orient import Osd
from autoscreen.settings import Settings


@pytest.fixture(autouse=True)
def no_osd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pages_mod, "detect", lambda _: Osd(0, 9.0))


def _png(path: Path, shade: int = 255) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 1000), (shade,) * 3).save(path)
    return path


def test_folder_at_any_depth_in_sorted_order(settings: Settings, tmp_path: Path) -> None:
    root = tmp_path / "in"
    _png(root / "b" / "deep" / "2.png")
    _png(root / "a.png", 10)
    (root / "~$lock.docx").write_bytes(b"x")
    (root / "broken.pdf").write_bytes(b"%PDF-nothing")
    got = collect([root], settings, tmp_path / "cache")
    assert [f.source.rel_path for f in got.files] == ["a.png", "b/deep/2.png", "broken.pdf"]
    assert got.skipped == 1
    assert [len(f.render.pages) for f in got.files] == [1, 1, 0]
    assert "unreadable" in got.files[2].source.flags


def test_copies_keep_their_own_pages(settings: Settings, tmp_path: Path) -> None:
    root = tmp_path / "in"
    _png(root / "a.png")
    _png(root / "b.png")
    first, copy = collect([root], settings, tmp_path / "cache").files
    assert copy.source.duplicate_of == first.source.file_id
    assert copy.render.pages[0].file_id == copy.source.file_id


def test_several_inputs_never_share_an_id(settings: Settings, tmp_path: Path) -> None:
    one, two = _png(tmp_path / "x" / "id.png"), _png(tmp_path / "y" / "id.png", 9)
    got = collect([two, one, one, tmp_path / "x"], settings, tmp_path / "cache")
    assert [f.source.rel_path for f in got.files] == ["x/id.png", "y/id.png"]
    assert len({f.source.file_id for f in got.files}) == 2


def test_missing_input(settings: Settings, tmp_path: Path) -> None:
    with pytest.raises(InputProblem):
        collect([tmp_path / "nope"], settings, tmp_path / "cache")
