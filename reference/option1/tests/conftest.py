import shutil
from pathlib import Path

import pytest

from autoscreen.settings import Settings, load_settings

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures"
APPLICANTS = FIXTURES / "applicants"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if shutil.which("tesseract") is None:
        skip = pytest.mark.skip(reason="tesseract not installed")
        for item in items:
            if "ocr" in item.keywords:
                item.add_marker(skip)


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings(REPO_ROOT / "config" / "settings.yaml")


@pytest.fixture(scope="session")
def ocr_cache_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One OCR cache for the whole test session, so fixtures are OCRed once."""
    return tmp_path_factory.mktemp("cache")


def fixture_file(route: str, folder_prefix: str, name_suffix: str) -> Path:
    folder = next(
        p for p in sorted((APPLICANTS / route).iterdir()) if p.name.startswith(folder_prefix)
    )
    return next(p for p in sorted(folder.iterdir()) if p.name.endswith(name_suffix))
