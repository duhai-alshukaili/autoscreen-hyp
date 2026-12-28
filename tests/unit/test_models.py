import json
from typing import Any

import pytest
from pydantic import ValidationError

from autoscreen.models import (
    Classification,
    Confidence,
    DegreeReading,
    DocType,
    Issue,
    JobType,
    PageReading,
    PageType,
    PageValues,
    ReadingRole,
    ReadingRoute,
    ReadOutcome,
    ReadValue,
    Route,
    RuleResult,
    RuleStatus,
    Severity,
    SourceFile,
)
from tests.unit.page_values import degree as page_degree
from tests.unit.page_values import page_values, value


def empty_values(**kw: object) -> dict[str, Any]:
    """A page on which nothing was found: every key present, every value null or empty."""
    return page_values(doc_type="UNKNOWN", **kw)


def degree(**kw: object) -> dict[str, Any]:
    return page_degree(None) | kw


def reading(**kw: object) -> PageReading:
    base: dict[str, object] = dict(
        file_id="F1",
        page=1,
        role=ReadingRole.FIRST,
        route=ReadingRoute.IMAGE,
        models={"m": "sha256:0"},
        prompt_versions={"PROMPT-READ-IMAGE": "1"},
        values=empty_values(),
        outcome=ReadOutcome.OK,
    )
    return PageReading.model_validate(base | kw)


def source_file(**kw: object) -> SourceFile:
    base: dict[str, object] = dict(
        file_id="F1",
        applicant_folder="A",
        rel_path="LECTURER_PREP/A/x.pdf",
        sha256="0" * 64,
        size=10,
        ext="pdf",
        original_name="x.pdf",
    )
    return SourceFile.model_validate(base | kw)


def test_models_are_frozen() -> None:
    sf = source_file()
    with pytest.raises(ValidationError):
        sf.size = 20


def test_unknown_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        source_file(surprise=1)


def test_json_has_sorted_keys_and_round_trips() -> None:
    major = {"raw": "تقنية المعلومات", "label": "التخصص"}
    r = reading(values=empty_values(degrees=[degree(degree_level="BACHELOR", major=major)]))
    text = r.to_json()
    assert "تقنية المعلومات" in text  # not escaped
    data = json.loads(text)
    assert list(data) == sorted(data)
    assert list(data["values"]) == sorted(data["values"])
    assert PageReading.model_validate_json(text) == r


def test_failed_read_cannot_carry_values() -> None:
    with pytest.raises(ValidationError):
        reading(outcome=ReadOutcome.READ_FAILED)
    assert reading(outcome=ReadOutcome.READ_FAILED, values=None).values is None


def test_successful_read_must_carry_values() -> None:
    with pytest.raises(ValidationError):
        reading(values=None)


@pytest.mark.parametrize("key", list(PageValues.model_fields))
def test_omitted_page_key_is_an_error_not_a_null(key: str) -> None:
    data = empty_values()
    del data[key]
    with pytest.raises(ValidationError):
        PageValues.model_validate(data)


@pytest.mark.parametrize("key", list(DegreeReading.model_fields))
def test_omitted_degree_key_is_an_error_not_a_null(key: str) -> None:
    data = degree()
    del data[key]
    with pytest.raises(ValidationError):
        DegreeReading.model_validate(data)


def test_json_schema_requires_every_key() -> None:
    """The schema sent to Ollama must demand every key, at every level."""
    schema = PageValues.model_json_schema()
    for part in [schema, *schema["$defs"].values()]:
        if part.get("type") == "object":
            assert sorted(part["required"]) == sorted(part["properties"])


def test_the_model_sees_descriptive_names_and_the_code_keeps_its_own() -> None:
    schema = PageValues.model_json_schema()
    parts = schema["$defs"]
    assert {"holder_name_in_english", "holder_name_in_arabic_script"} <= set(schema["properties"])
    assert {"cumulative_gpa", "award_or_graduation_date"} <= set(
        parts["DegreeReading"]["properties"]
    )
    assert "test_name" in parts["EnglishTestReading"]["properties"]
    sent = json.dumps(schema)
    assert not any(f'"{old}"' in sent for old in ("gpa", "award_date", "name", "holder_name_ar"))

    data = degree()
    data["cumulative_gpa"] = value("3.42")
    del data["gpa"]
    read = DegreeReading.model_validate(data)
    assert read.gpa.raw == "3.42"
    assert "gpa" in read.model_dump()
    assert DegreeReading.model_validate_json(read.to_json()) == read


def test_no_note_for_developers_is_sent_to_the_model() -> None:
    schema = PageValues.model_json_schema()
    names = ("ReadValue", "DegreeReading", "EnglishTestReading")
    assert all("description" not in part for part in (schema, *(schema["$defs"][n] for n in names)))


def test_raw_values_are_text() -> None:
    with pytest.raises(ValidationError):
        DegreeReading.model_validate(degree(gpa={"raw": 3.42, "label": None}))


def test_a_value_is_always_an_object_and_its_raw_may_be_null() -> None:
    """gemma4 answered null for nearly every value when the whole object could be null."""
    assert ReadValue.model_validate(value()).raw is None
    for data in (empty_values(nationality=None), empty_values(degrees=[degree(gpa=None)])):
        with pytest.raises(ValidationError):
            PageValues.model_validate(data)
    schema = PageValues.model_json_schema()
    for part in [schema, *schema["$defs"].values()]:
        for prop in part.get("properties", {}).values():
            assert {"$ref": "#/$defs/ReadValue"} not in prop.get("anyOf", [])


def test_page_can_list_two_degrees() -> None:
    levels = [degree(degree_level="BACHELOR"), degree(degree_level="MASTER")]
    assert len(PageValues.model_validate(empty_values(degrees=levels)).degrees) == 2


def test_confidence_is_a_level_not_a_number() -> None:
    kw: dict[str, Any] = dict(rule_id="LP-AGE", status=RuleStatus.PASS, reason="x")
    assert RuleResult(confidence=Confidence.HIGH, **kw).confidence == "HIGH"
    with pytest.raises(ValidationError):
        RuleResult(confidence=0.9, **kw)


def test_issue_stage_range() -> None:
    kw: dict[str, Any] = dict(applicant_id=None, code="c", message="m", severity=Severity.INFO)
    assert Issue(stage=5, **kw).stage == 5
    with pytest.raises(ValidationError):
        Issue(stage=6, **kw)


def test_enum_values_match_spec() -> None:
    assert {s.value for s in RuleStatus} == {"PASS", "FAIL", "UNKNOWN", "NOT_ASSESSED"}
    assert {c.value for c in Classification} == {"ELIGIBLE", "INELIGIBLE", "NEEDS_REVIEW"}
    assert {c.value for c in Confidence} == {"HIGH", "MEDIUM", "LOW", "CONFLICT"}
    assert {r.value for r in Route} == {
        "LECTURER_PREP",
        "INTERNAL_REPLACEMENT",
        "ACADEMIC_FACULTY",
    }
    assert {j.value for j in JobType} == {"Lecturer Preparing", "Lecturer", "Assistant Professor"}
    assert len(PageType) == 12


def test_every_page_type_is_also_a_document_type() -> None:
    page_types = {t.value for t in PageType}
    doc_types = {t.value for t in DocType}
    assert page_types < doc_types
    levels = {f"{lv}_{k}" for lv in ("BACHELOR", "MASTER", "PHD") for k in ("CERT", "TRANSCRIPT")}
    assert doc_types - page_types == levels | {"UNREADABLE"}
