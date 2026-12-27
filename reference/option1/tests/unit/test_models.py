import json

import pytest
from pydantic import ValidationError

from autoscreen.models import (
    BBox,
    Classification,
    DocType,
    FieldValue,
    JobType,
    Route,
    RuleResult,
    RuleStatus,
    SourceFile,
)


def _source_file(**kw: object) -> SourceFile:
    base: dict[str, object] = dict(
        file_id="f1",
        applicant_folder="A",
        rel_path="LECTURER_PREP/A/x.pdf",
        sha256="0" * 64,
        size=10,
        ext="pdf",
        original_name="x.pdf",
    )
    base.update(kw)
    return SourceFile.model_validate(base)


def test_models_are_frozen() -> None:
    sf = _source_file()
    with pytest.raises(ValidationError):
        sf.size = 20  # type: ignore[misc]


def test_unknown_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        _source_file(surprise=1)


def test_json_has_sorted_keys_and_round_trips() -> None:
    fv = FieldValue(
        field="date_of_birth",
        raw="31/08/1995",
        value="1995-08-31",
        doc_id="d1",
        page=1,
        bbox=BBox(x0=1, y0=2, x1=3, y1=4),
        pattern_id="EXT-ID-DOB-01",
        confidence=0.9,
    )
    text = fv.to_json()
    data = json.loads(text)
    assert list(data) == sorted(data)
    assert FieldValue.model_validate_json(text) == fv


def test_to_json_is_stable() -> None:
    assert _source_file(flags=("b", "a")).to_json() == _source_file(flags=("b", "a")).to_json()


def test_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        RuleResult(rule_id="LP-AGE", status=RuleStatus.PASS, reason="x", confidence=1.5)


def test_enum_values_match_spec() -> None:
    assert {s.value for s in RuleStatus} == {"PASS", "FAIL", "UNKNOWN", "NOT_ASSESSED"}
    assert {c.value for c in Classification} == {"ELIGIBLE", "INELIGIBLE", "NEEDS_REVIEW"}
    assert {r.value for r in Route} == {
        "LECTURER_PREP",
        "INTERNAL_REPLACEMENT",
        "ACADEMIC_FACULTY",
    }
    assert {j.value for j in JobType} == {"Lecturer Preparing", "Lecturer", "Assistant Professor"}
    assert len(DocType) == 17
    assert "UNREADABLE" in DocType.__members__
