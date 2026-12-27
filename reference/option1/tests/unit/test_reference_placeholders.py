from pathlib import Path

import pytest
import yaml

REF_FILES = [
    "gpa_scales.yaml",
    "countries.yaml",
    "institutions.yaml",
    "name_variants.yaml",
    "field_taxonomy.yaml",
    "branch_fields.yaml",
    "english_related.yaml",
    "english_exempt_countries.yaml",
]


@pytest.mark.parametrize("name", REF_FILES)
def test_reference_file_has_header_and_status(repo_root: Path, name: str) -> None:
    path = repo_root / "config/reference" / name
    text = path.read_text(encoding="utf-8")
    assert text.startswith("#"), "header comment missing"
    assert "Used by:" in text
    data = yaml.safe_load(text)
    assert data["status"] in {"PLACEHOLDER", "FROM_ANNOUNCEMENT"}


def test_exempt_countries_match_announcement(repo_root: Path) -> None:
    data = yaml.safe_load(
        (repo_root / "config/reference/english_exempt_countries.yaml").read_text(encoding="utf-8")
    )
    assert sorted(c["code"] for c in data["countries"]) == ["AU", "CA", "GB", "IE", "NZ", "US"]


def test_rankings_readme_exists(repo_root: Path) -> None:
    assert "PLACEHOLDER" in (repo_root / "config/reference/rankings/README.md").read_text(
        encoding="utf-8"
    )
