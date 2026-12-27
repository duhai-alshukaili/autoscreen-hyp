from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from autoscreen.classify.lexicon import Lexicon, load_lexicon
from autoscreen.classify.match import PhraseMatcher
from autoscreen.models import DocType
from autoscreen.settings import Settings
from tests.conftest import REPO_ROOT

PATH = REPO_ROOT / "config/lexicons/doc_types.yaml"


def raw() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(PATH.read_text(encoding="utf-8"))
    return data


def test_real_lexicon_loads() -> None:
    lex = load_lexicon(PATH)
    assert lex.status == "PROVISIONAL"
    assert len(lex.entries) > 100


def test_every_classifiable_type_has_a_positive_cue() -> None:
    lex = load_lexicon(PATH)
    positive = {t for e in lex.entries if not e.negative for t in e.doc_types}
    positive |= {t for e in lex.layout for t in e.doc_types}
    missing = set(DocType) - positive - {DocType.UNKNOWN, DocType.UNREADABLE}
    assert missing == set()


def test_both_languages_present() -> None:
    lex = load_lexicon(PATH)
    assert {e.lang for e in lex.entries} >= {"en", "ar"}


def test_slots_match_settings(settings: Settings) -> None:
    lex = load_lexicon(PATH)
    assert set(lex.slot_expected) == set(settings.ingest.slot_labels)
    assert {s.slot for s in lex.metadata.slots} <= set(settings.ingest.slot_labels)


def test_every_phrase_compiles(settings: Settings) -> None:
    for e in load_lexicon(PATH).entries:
        if e.phrase:
            PhraseMatcher(e.phrase, e.lang, 8, 1)


def test_duplicate_ids_rejected() -> None:
    data = raw()
    data["entries"].append(dict(data["entries"][0]))
    with pytest.raises(ValidationError, match="duplicate lexicon ids"):
        Lexicon.model_validate(data)


def test_unknown_pattern_rejected() -> None:
    data = raw()
    data["entries"].append(
        {
            "id": "LEX-T-99",
            "doc_types": ["CV"],
            "mode": "pattern",
            "pattern": "STR-NOPE",
            "weight": 1,
        }
    )
    with pytest.raises(ValidationError, match="unknown patterns"):
        Lexicon.model_validate(data)


def test_bad_regex_rejected() -> None:
    data = raw()
    data["patterns"][0]["regex"] = "("
    with pytest.raises(ValidationError, match="bad regex"):
        Lexicon.model_validate(data)


def test_unknown_doc_type_rejected() -> None:
    data = raw()
    data["entries"][0]["doc_types"] = ["DIPLOMA"]
    with pytest.raises(ValidationError):
        Lexicon.model_validate(data)


def test_mode_fields_checked() -> None:
    data = raw()
    data["entries"][0]["mode"] = "word"  # "identity card" is two words
    with pytest.raises(ValidationError, match="single word"):
        Lexicon.model_validate(data)
