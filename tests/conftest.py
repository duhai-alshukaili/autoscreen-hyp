from pathlib import Path

import pytest

from autoscreen.settings import Settings, load_settings

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings(REPO_ROOT / "config" / "settings.yaml")
