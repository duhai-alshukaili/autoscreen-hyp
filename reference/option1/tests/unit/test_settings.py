from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from autoscreen.settings import load_settings


def test_settings_load(repo_root: Path) -> None:
    s = load_settings(repo_root / "config/settings.yaml")
    assert s.ingest.min_text_layer_words == 20
    assert s.ingest.max_pages_per_file == 10
    assert s.ocr.dpi == 300
    assert s.ocr.languages == "eng+ara"
    assert s.rules.fail_min_confidence == 0.85
    assert s.classify.fuzzy_min_phrase_len == 8
    assert s.extract.date_order == "day_first"


def test_unknown_key_rejected(repo_root: Path, tmp_path: Path) -> None:
    data = yaml.safe_load((repo_root / "config/settings.yaml").read_text(encoding="utf-8"))
    data["rules"]["typo_key"] = 1
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(p)
