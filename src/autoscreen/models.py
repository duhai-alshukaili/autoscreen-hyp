"""Shared data contracts for all pipeline stages.

The contract is described in docs/specs/data-model.md. Keep both in sync.

All models are immutable (``frozen=True``), reject unknown fields, and serialize with sorted keys
via :meth:`AutoScreenModel.to_json`. Sequences are tuples so they cannot be mutated in place;
dict-valued fields are frozen at the attribute level only (the dict itself is not deep-frozen),
so code must never mutate them.
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import StrEnum
from typing import Any, Generic, Self, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

M = TypeVar("M", bound=BaseModel)


class AutoScreenModel(BaseModel):
    """Base for every shared model: frozen, strict about unknown fields, sorted JSON."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    def to_json(self) -> str:
        """Serialize to JSON with sorted keys, so output is byte-stable."""
        data = self.model_dump(mode="json")
        return json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class PageType(StrEnum):
    """What a reader may call one page (docs/specs/01-first-reading.md, step 1.1)."""

    NATIONAL_ID = "NATIONAL_ID"
    CV = "CV"
    DEGREE_CERTIFICATE = "DEGREE_CERTIFICATE"
    TRANSCRIPT = "TRANSCRIPT"
    GRADUATION_LETTER = "GRADUATION_LETTER"
    EQUIVALENCY = "EQUIVALENCY"
    IELTS_TRF = "IELTS_TRF"
    TOEFL_REPORT = "TOEFL_REPORT"
    EXPERIENCE_LETTER = "EXPERIENCE_LETTER"
    OTHER_CERT = "OTHER_CERT"
    PHOTO = "PHOTO"
    UNKNOWN = "UNKNOWN"


class DocType(StrEnum):
    """Type of a whole document, decided in Python in Stage 3.

    A certificate or transcript gets a level only when the degree level is HIGH. Otherwise it
    stays DEGREE_CERTIFICATE or TRANSCRIPT.
    """

    NATIONAL_ID = "NATIONAL_ID"
    CV = "CV"
    BACHELOR_CERT = "BACHELOR_CERT"
    BACHELOR_TRANSCRIPT = "BACHELOR_TRANSCRIPT"
    MASTER_CERT = "MASTER_CERT"
    MASTER_TRANSCRIPT = "MASTER_TRANSCRIPT"
    PHD_CERT = "PHD_CERT"
    PHD_TRANSCRIPT = "PHD_TRANSCRIPT"
    DEGREE_CERTIFICATE = "DEGREE_CERTIFICATE"
    TRANSCRIPT = "TRANSCRIPT"
    GRADUATION_LETTER = "GRADUATION_LETTER"
    EQUIVALENCY = "EQUIVALENCY"
    IELTS_TRF = "IELTS_TRF"
    TOEFL_REPORT = "TOEFL_REPORT"
    EXPERIENCE_LETTER = "EXPERIENCE_LETTER"
    OTHER_CERT = "OTHER_CERT"
    PHOTO = "PHOTO"
    UNKNOWN = "UNKNOWN"
    UNREADABLE = "UNREADABLE"


class Confidence(StrEnum):
    """Set by Python from agreement and checks, never by a model (03-cross-check.md, 3.4)."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    CONFLICT = "CONFLICT"


class RuleStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_ASSESSED = "NOT_ASSESSED"


class Classification(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class Route(StrEnum):
    LECTURER_PREP = "LECTURER_PREP"
    INTERNAL_REPLACEMENT = "INTERNAL_REPLACEMENT"
    ACADEMIC_FACULTY = "ACADEMIC_FACULTY"


class JobType(StrEnum):
    """Values of the register ``JobType`` column."""

    LECTURER_PREPARING = "Lecturer Preparing"
    LECTURER = "Lecturer"
    ASSISTANT_PROFESSOR = "Assistant Professor"


class DegreeLevel(StrEnum):
    BACHELOR = "BACHELOR"
    MASTER = "MASTER"
    PHD = "PHD"


class ReadingRole(StrEnum):
    FIRST = "first"
    IMAGE_READING_1 = "image_reading_1"  # first reader's image reading, kept on Arabic pages
    SECOND = "second"


class ReadingRoute(StrEnum):
    IMAGE = "image"
    TEXT_LAYER = "text_layer"
    ARABIC = "arabic"


class ReadOutcome(StrEnum):
    OK = "ok"
    READ_FAILED = "read_failed"


class Severity(StrEnum):
    INFO = "info"
    WARN = "warn"
    BLOCK = "block"


class InventoryStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"
    PRESENT_LOW_CONFIDENCE = "present_low_confidence"
    DUPLICATE = "duplicate"


class Issue(AutoScreenModel):
    applicant_id: str | None  # None: about the run, not one applicant
    stage: int = Field(ge=0, le=5)
    code: str
    message: str
    severity: Severity


# ---------------------------------------------------------------------------
# Stage 0: files and page images
# ---------------------------------------------------------------------------


class RegisterRow(AutoScreenModel):
    sno: int
    candidate_name: str
    register_id: str | None = None
    country: str | None = None
    english_self_reported: str | None = None  # a claim to check, never evidence
    job_code: str | None = None
    specialization: str | None = None
    job_type: JobType | None = None
    program_code: str | None = None


class SourceFile(AutoScreenModel):
    file_id: str
    applicant_folder: str
    rel_path: str
    sha256: str
    size: int = Field(ge=0)
    ext: str  # lower-cased, without dot
    real_format: str | None = None  # from magic bytes; None if unknown
    application_number: str | None = None
    slot_label: str | None = None
    upload_uuid: str | None = None
    original_name: str
    duplicate_of: str | None = None  # file_id of the canonical copy
    flags: tuple[str, ...] = ()


class PngPaths(AutoScreenModel):
    """The two copies of one upright page, relative to the cache folder."""

    reader: str
    transcriber: str


class PageImage(AutoScreenModel):
    file_id: str
    page: int = Field(ge=1)
    png_paths: PngPaths
    image_size: tuple[int, int]  # width, height of the reader copy, once upright
    source_size: tuple[int, int]  # pixels of the source picture, or points of a PDF page
    rotation: int = 0  # degrees clockwise applied to turn the page upright
    orientation_confidence: float | None = None  # None: Tesseract gave no answer
    flags: tuple[str, ...] = ()
    text_layer: str = ""


class Applicant(AutoScreenModel):
    applicant_id: str  # application number
    route: Route
    folder_name: str
    register_row: RegisterRow | None = None
    files: tuple[SourceFile, ...] = ()
    link_score: float | None = None
    issues: tuple[Issue, ...] = ()


class IngestResult(AutoScreenModel):
    """Everything Stage 0 produces for one route. Later stages never open applicant files."""

    route: Route
    applicants: tuple[Applicant, ...] = ()  # sorted by register Sno, then folder name
    pages: dict[str, tuple[PageImage, ...]] = Field(default_factory=dict)  # file_id -> pages
    skipped_files: tuple[str, ...] = ()  # rel paths that are not applicant documents
    register_rows_without_folder: tuple[RegisterRow, ...] = ()
    issues: tuple[Issue, ...] = ()  # about the run, not one applicant


# ---------------------------------------------------------------------------
# Model client
# ---------------------------------------------------------------------------


class FailureKind(StrEnum):
    """Why a page could not be read (docs/specs/llm-client.md, "Failures")."""

    CUT_OFF = "cut_off"
    SCHEMA_IGNORED = "schema_ignored"
    EMPTY = "empty"
    MODEL_ERROR = "model_error"


class ModelCall(AutoScreenModel):
    model: str
    digest: str
    prompt_id: str
    prompt_version: str
    options: dict[str, Any] = Field(default_factory=dict)
    cache_key: str
    outcome: ReadOutcome
    raw_response: str
    seconds: float = Field(ge=0)  # of the original call, also when it came from the cache


class TextRead(AutoScreenModel):
    """A plain transcription."""

    text: str
    calls: tuple[ModelCall, ...]  # every attempt, in order


class FieldsRead(AutoScreenModel, Generic[M]):
    """An answer that follows the schema."""

    values: M
    calls: tuple[ModelCall, ...]


class ReadFailure(AutoScreenModel):
    """READ_FAILED: the page was not read. Never the same as "nothing is printed"."""

    kind: FailureKind
    detail: str  # names fields and codes, never values from the page
    calls: tuple[ModelCall, ...]


# ---------------------------------------------------------------------------
# Stages 1 and 2: the page schema both readers fill in
#
# No field here has a default. A key the model leaves out must fail validation, because an
# omitted key is not the same as "the page does not show this", which the model states as a null
# raw.
#
# These classes have no docstrings, because Pydantic would send them to the model. An alias is the
# name the model sees: descriptive names gave fewer wrong values (01-first-reading.md, step 1.1).
# ---------------------------------------------------------------------------


# Always an object, also when nothing is printed. When the whole object could be null, gemma4
# answered null for nearly every value (docs/specs/01-first-reading.md, step 1.1).
class ReadValue(AutoScreenModel):
    raw: str | None  # exactly as printed, numbers included; None: not on the page
    label: str | None  # the printed label beside it


class DegreeReading(AutoScreenModel):
    model_config = ConfigDict(populate_by_name=True)

    degree_level: DegreeLevel | None
    degree_title: ReadValue
    major: ReadValue
    institution: ReadValue
    institution_country: ReadValue
    award_date: ReadValue = Field(alias="award_or_graduation_date")
    gpa: ReadValue = Field(alias="cumulative_gpa")
    gpa_scale: ReadValue
    classification: ReadValue


class EnglishTestReading(AutoScreenModel):
    model_config = ConfigDict(populate_by_name=True)

    name: ReadValue = Field(alias="test_name")
    overall: ReadValue
    listening: ReadValue
    reading: ReadValue
    writing: ReadValue
    speaking: ReadValue
    test_date: ReadValue
    module: ReadValue
    is_ukvi: ReadValue  # the printed UKVI wording; raw is null when none is printed


class EquivalencyReading(AutoScreenModel):
    decision_date: ReadValue
    decision_reference: ReadValue


class EmploymentReading(AutoScreenModel):
    current_employer: ReadValue
    current_position: ReadValue
    branch: ReadValue


# What one reader found on one page. Its JSON schema is sent to the model.
class PageValues(AutoScreenModel):
    model_config = ConfigDict(populate_by_name=True)

    doc_type: PageType
    holder_name_en: ReadValue = Field(alias="holder_name_in_english")
    holder_name_ar: ReadValue = Field(alias="holder_name_in_arabic_script")
    civil_id_number: ReadValue
    other_id_numbers: tuple[ReadValue, ...]
    date_of_birth: ReadValue
    nationality: ReadValue
    mrz_lines: tuple[str, ...]
    degrees: tuple[DegreeReading, ...]
    english_test: EnglishTestReading | None
    equivalency: EquivalencyReading | None
    employment: EmploymentReading | None


class Transcription(AutoScreenModel):
    file_id: str
    page: int = Field(ge=1)
    model: str
    text: str
    flags: tuple[str, ...] = ()
    seconds: float = Field(ge=0)


class PageReading(AutoScreenModel):
    file_id: str
    page: int = Field(ge=1)
    role: ReadingRole
    route: ReadingRoute
    models: dict[str, str]  # model name -> digest
    prompt_versions: dict[str, str]  # prompt id -> version
    values: PageValues | None
    outcome: ReadOutcome

    @model_validator(mode="after")
    def _failed_is_not_empty(self) -> Self:
        """A failed read must not look like a page on which nothing is printed."""
        if (self.outcome is ReadOutcome.OK) != (self.values is not None):
            raise ValueError("values must be present when outcome is ok, and absent otherwise")
        return self


# ---------------------------------------------------------------------------
# Stage 3: documents, checked values, facts
# ---------------------------------------------------------------------------


class Document(AutoScreenModel):
    doc_id: str
    file_id: str
    pages: tuple[int, ...]
    doc_type: DocType
    degree_level: DegreeLevel | None = None
    slot_label: str | None = None
    flags: tuple[str, ...] = ()


class Inventory(AutoScreenModel):
    applicant_id: str
    required: dict[str, InventoryStatus]  # requirement name -> status
    extras: tuple[str, ...] = ()  # doc_ids
    unknowns: tuple[str, ...] = ()  # doc_ids
    issues: tuple[Issue, ...] = ()


class CheckResult(AutoScreenModel):
    check_id: str  # for example CHK-MRZ-DIGITS
    passed: bool


class FieldValue(AutoScreenModel):
    """One checked value with both readings behind it."""

    field: str
    degree_level: DegreeLevel | None = None
    # Normalized value, always text so JSON round-trips exactly: dates are ISO "YYYY-MM-DD", or a
    # year alone when nothing else is printed. None: the readings differ, or a check rejected it.
    value: str | None
    scale: str | None = None
    doc_id: str
    page: int = Field(ge=1)
    first: ReadValue | None = None
    second: ReadValue | None = None
    third: str | None = None  # Arabic pages: the first reader's own image reading
    checks: tuple[CheckResult, ...] = ()
    confidence: Confidence
    flags: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


class Conflict(AutoScreenModel):
    field: str
    values: tuple[FieldValue, ...]
    note: str = ""


class Identity(AutoScreenModel):
    names: tuple[FieldValue, ...] = ()
    civil_id: FieldValue | None = None
    dob: FieldValue | None = None
    nationality: FieldValue | None = None


class DegreeFacts(AutoScreenModel):
    level: DegreeLevel
    level_evidence: FieldValue | None = None
    award_evidence: FieldValue | None = None  # the level on a page that proves the award
    title: FieldValue | None = None
    major: FieldValue | None = None
    field_code: str | None = None
    institution: FieldValue | None = None
    country: FieldValue | None = None
    award_date: FieldValue | None = None
    classification: FieldValue | None = None
    gpa_raw: FieldValue | None = None
    gpa_scale: str | None = None
    gpa_4: float | None = None  # on another scale, only through an approved conversion table
    has_equivalency: bool | None = False  # None: a page may be one, but its type is unsure
    equivalency_evidence: FieldValue | None = None  # the degree level on the decision itself
    supporting_docs: tuple[str, ...] = ()  # doc_ids


class EnglishFacts(AutoScreenModel):
    test: str | None  # None: the readings do not show which test it is
    overall: FieldValue | None = None
    sections: dict[str, FieldValue] = Field(default_factory=dict)
    test_date: FieldValue | None = None
    is_ukvi: FieldValue | None = None
    module: FieldValue | None = None
    doc_id: str


class EmploymentFacts(AutoScreenModel):
    """Weak evidence only (CV mentions)."""

    current_employer: FieldValue | None = None
    current_position: FieldValue | None = None
    branch: FieldValue | None = None


class RegisterChecks(AutoScreenModel):
    """Register against documents. Cross-checks only, never evidence. None: not comparable."""

    english_agrees: bool | None = None
    civil_id_agrees: bool | None = None
    notes: tuple[str, ...] = ()


class ApplicantFacts(AutoScreenModel):
    """What the rules may use. A value with confidence below HIGH never decides a rule."""

    applicant_id: str
    identity: Identity = Field(default_factory=Identity)
    degrees: tuple[DegreeFacts, ...] = ()
    english: tuple[EnglishFacts, ...] = ()
    employment: EmploymentFacts = Field(default_factory=EmploymentFacts)
    register_checks: RegisterChecks = Field(default_factory=RegisterChecks)
    conflicts: tuple[Conflict, ...] = ()


class PageCheck(AutoScreenModel):
    """How one page was read. Every page has one, also when no value was found on it."""

    file_id: str
    doc_id: str
    page: int = Field(ge=1)
    route: ReadingRoute
    first_type: PageType | None  # None: that reading failed
    second_type: PageType | None
    flags: tuple[str, ...] = ()


class ApplicantCheck(AutoScreenModel):
    """Everything Stage 3 finds out about one applicant."""

    applicant: Applicant
    documents: tuple[Document, ...] = ()
    inventory: Inventory
    pages: tuple[PageCheck, ...] = ()
    values: tuple[FieldValue, ...] = ()  # every value on every page
    facts: ApplicantFacts
    issues: tuple[Issue, ...] = ()  # of all stages so far
    screening: Screening | None = None  # Stage 4; None when only Stages 0 to 3 were run


# ---------------------------------------------------------------------------
# Stage 4: rules
# ---------------------------------------------------------------------------


class RuleResult(AutoScreenModel):
    rule_id: str
    status: RuleStatus
    reason: str
    evidence: tuple[FieldValue, ...] = ()
    params_used: dict[str, Any] = Field(default_factory=dict)
    confidence: Confidence | None = None  # None: no value was available, or not assessed


class Screening(AutoScreenModel):
    applicant_id: str
    classification: Classification
    summary_reason: str
    rule_results: tuple[RuleResult, ...] = ()
    blocking_issues: tuple[Issue, ...] = ()


ApplicantCheck.model_rebuild()  # it names Screening, defined here


# ---------------------------------------------------------------------------
# Stage 5: run manifest
# ---------------------------------------------------------------------------


class RunManifest(AutoScreenModel):
    run_id: str
    timestamp: datetime
    route: Route
    announcement_id: str | None = None
    announcement_version: str | None = None
    config_hashes: dict[str, str] = Field(default_factory=dict)  # rel path -> sha256
    autoscreen_version: str
    git_commit: str | None = None
    python_version: str
    ollama_version: str | None = None
    model_digests: dict[str, str] = Field(default_factory=dict)  # model name -> digest
    prompt_versions: dict[str, str] = Field(default_factory=dict)  # prompt id -> version
    model_options: dict[str, Any] = Field(default_factory=dict)
    input_fingerprint: tuple[str, ...] = ()  # sorted file hashes
    counts_by_classification: dict[str, int] = Field(default_factory=dict)
