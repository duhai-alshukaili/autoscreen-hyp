from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from autoscreen.ingest.files import make_source_file
from autoscreen.ingest.pages import FileRender, render_file
from autoscreen.settings import Settings, load_settings

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures"
APPLICANTS = FIXTURES / "applicants"


def _render(path: Path, settings: Settings, cache: Path) -> FileRender:
    sf = make_source_file(path, APPLICANTS, path.parent.name, settings.ingest.slot_labels)
    return render_file(sf, path, settings, cache)


def render_many(paths: Iterable[Path], settings: Settings, cache: Path) -> list[FileRender]:
    """Render different documents side by side. PyMuPDF is not thread-safe, so in processes."""
    with ProcessPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(_render, p, settings, cache) for p in paths]
        return [j.result() for j in jobs]


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings(REPO_ROOT / "config" / "settings.yaml")


@pytest.fixture(scope="session")
def page_cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One page cache for the whole session, so the made-up documents are rendered once."""
    return tmp_path_factory.mktemp("cache")
