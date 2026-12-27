from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from autoscreen.settings import Settings, load_settings

Change = Callable[[dict[str, Any]], object]


def test_real_settings_load(settings: Settings) -> None:
    assert settings.ollama.base_url == "http://192.168.0.161:11434"
    assert settings.ollama.min_version == "0.34.1"
    assert settings.models.first_reader == "qwen3-vl:8b-instruct"
    assert settings.arabic_route.trigger_fields == (
        "degree_title",
        "major",
        "institution",
        "award_date",
    )
    assert settings.arabic_route.first_reader_can_veto is False
    assert settings.image.reader_long_edge_px == 2000
    assert settings.pages.max_pages_per_file == 10
    assert settings.linking.name_match_min == 90
    assert "Bachelor_Tanscript_" in settings.ingest.slot_labels  # misspelled by the portal
    assert settings.ingest.skip_patterns == ("~$*",)


def test_settings_are_frozen(settings: Settings) -> None:
    with pytest.raises(ValidationError):
        settings.ollama.seed = 2


BAD: dict[str, Change] = {
    "unknown_section": lambda d: d.update(typo={}),
    "unknown_key": lambda d: d["image"].update(typo=1),
    "missing_section": lambda d: d.pop("models"),
    "missing_key": lambda d: d["ollama"].pop("num_ctx"),
    "public_scheme": lambda d: d["ollama"].update(base_url="ftp://192.168.0.161"),
    "bad_version": lambda d: d["ollama"].update(min_version="latest"),
    "answer_fills_context": lambda d: d["ollama"].update(num_predict_reader=8192),
    "retry_not_smaller": lambda d: d["image"].update(retry_long_edge_px=2000),
    "bad_keep_alive": lambda d: d["ollama"].update(keep_alive="forever"),
    "zero_context": lambda d: d["ollama"].update(num_ctx=0),
    "ratio_above_100": lambda d: d["linking"].update(name_match_min=101),
    "zero_pages": lambda d: d["pages"].update(max_pages_per_file=0),
    "unknown_trigger": lambda d: d["arabic_route"].update(trigger_fields=["majr"]),
    "no_trigger": lambda d: d["arabic_route"].update(trigger_fields=[]),
    "cloud_model": lambda d: d["models"].update(second_reader="gemma4:31b-cloud"),
    "cloud_model_upper": lambda d: d["models"].update(first_reader="qwen3-vl:235B-Cloud "),
    "empty_model": lambda d: d["models"].update(first_reader=""),
}


@pytest.mark.parametrize("case", BAD)
def test_bad_settings_refused(case: str, repo_root: Path, tmp_path: Path) -> None:
    data = yaml.safe_load((repo_root / "config/settings.yaml").read_text(encoding="utf-8"))
    BAD[case](data)
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(path)
