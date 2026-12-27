"""Shared data contracts for all pipeline stages.

The field lists here are the contract described in docs/specs/data-model.md. Keep both in sync.

All models are immutable (``frozen=True``), reject unknown fields, and serialize with sorted keys
via :meth:`AutoScreenModel.to_json`. Sequences are tuples so they cannot be mutated in place;
dict-valued fields are frozen at the attribute level only (the dict itself is not deep-frozen),
so code must never mutate them.
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------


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


class DocType(StrEnum):
    """Document type taxonomy (docs/specs/01-identification.md)."""

    NATIONAL_ID = "NATIONAL_ID"
    CV = "CV"
    BACHELOR_CERT = "BACHELOR_CERT"
    BACHELOR_TRANSCRIPT = "BACHELOR_TRANSCRIPT"
    MASTER_CERT = "MASTER_CERT"
    MASTER_TRANSCRIPT = "MASTER_TRANSCRIPT"
    PHD_CERT = "PHD_CERT"
    PHD_TRANSCRIPT = "PHD_TRANSCRIPT"
    EQUIVALENCY = "EQUIVALENCY"
    GRADUATION_LETTER = "GRADUATION_LETTER"
    IELTS_TRF = "IELTS_TRF"
    TOEFL_REPORT = "TOEFL_REPORT"
    EXPERIENCE_LETTER = "EXPERIENCE_LETTER"
    OTHER_CERT = "OTHER_CERT"
    PHOTO = "PHOTO"
    UNKNOWN = "UNKNOWN"
    UNREADABLE = "UNREADABLE"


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


class TextSource(StrEnum):
    TEXT_LAYER = "text_layer"
    OCR = "ocr"


class Severity(StrEnum):
    INFO = "info"
    WARN = "warn"
    BLOCK = "block"


class FieldStatus(StrEnum):
    OK = "ok"
    CONFLICT = "conflict"


class InventoryStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"
    PRESENT_LOW_CONFIDENCE = "present_low_confidence"
    DUPLICATE = "duplicate"


class DegreeLevel(StrEnum):
    BACHELOR = "BACHELOR"
    MASTER = "MASTER"
    PHD = "PHD"
    OTHER = "OTHER"


class RuleScope(StrEnum):
    SCREEN = "screen"
    NOT_ASSESSED = "not_assessed"


class RuleSeverity(StrEnum):
    HARD = "hard"
    ADVISORY = "advisory"


# ---------------------------------------------------------------------------
# Helper models
# ---------------------------------------------------------------------------


class BBox(AutoScreenModel):
    """Axis-aligned box in page pixel (OCR) or point (text layer) coordinates."""

    x0: float
    y0: float
    x1: float
    y1: float


class Word(AutoScreenModel):
    text: str
    bbox: BBox
    conf: float | None = None  # 0-100 for OCR; None for text-layer words


class Issue(AutoScreenModel):
    applicant_id: str | None
    stage: int = Field(ge=0, le=4)
    code: str
    message: str
    severity: Severity


class EvidenceRef(AutoScreenModel):
    """Pointer from a verdict to its source: file, page, raw text, extraction rule, confidence."""

    file_id: str
    doc_id: str | None = None
    page: int | None = None
    bbox: BBox | None = None
    raw: str
    pattern_id: str | None = None
    field: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class DocCandidate(AutoScreenModel):
    doc_type: DocType
    score: float


class ClassifierEvidence(AutoScreenModel):
    """One lexicon entry or structural pattern that fired while classifying a page."""

    page: int
    signal: str  # content | structural | layout | metadata
    entry_id: str
    matched_text: str
    weight: float
    doc_type: DocType
    negative: bool = False


class Conflict(AutoScreenModel):
    field: str
    values: tuple[str, ...]
    sources: tuple[EvidenceRef, ...]
    note: str = ""


# ---------------------------------------------------------------------------
# Stage 0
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
    real_format: str | None = None  # from magic bytes: pdf, jpeg, png, ... or None if unknown
    application_number: str | None = None
    slot_label: str | None = None
    upload_uuid: str | None = None
    original_name: str
    duplicate_of: str | None = None  # file_id of the canonical copy
    flags: tuple[str, ...] = ()


class PageText(AutoScreenModel):
    file_id: str
    page: int = Field(ge=1)
    source: TextSource
    raw_text: str
    norm_text: str
    words: tuple[Word, ...] = ()
    mean_conf: float | None = None
    scripts: tuple[str, ...] = ()
    rotation: int = 0
    image_size: tuple[int, int] | None = None
    flags: tuple[str, ...] = ()


class Applicant(AutoScreenModel):
    applicant_id: str  # application number
    route: Route
    folder_name: str
    register_row: RegisterRow | None = None
    files: tuple[SourceFile, ...] = ()
    link_score: float | None = None
    issues: tuple[Issue, ...] = ()


class IngestResult(AutoScreenModel):
    """Everything Stage 0 produces for one route. Later stages never touch raw files."""

    route: Route
    applicants: tuple[Applicant, ...] = ()  # sorted by register Sno, then folder name
    pages: dict[str, tuple[PageText, ...]] = Field(default_factory=dict)  # file_id -> pages
    skipped_files: tuple[str, ...] = ()  # rel paths that are not applicant documents
    register_rows_without_folder: tuple[RegisterRow, ...] = ()
    issues: tuple[Issue, ...] = ()  # run-level issues (not tied to one applicant)
    ocr_fingerprint: str
    tesseract_version: str | None = None
    tesseract_languages: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Stage 1
# ---------------------------------------------------------------------------


class Document(AutoScreenModel):
    doc_id: str
    applicant_id: str
    file_id: str
    pages: tuple[int, ...]
    doc_type: DocType
    confidence: float = Field(ge=0.0, le=1.0)
    candidates: tuple[DocCandidate, ...] = ()
    evidence: tuple[ClassifierEvidence, ...] = ()
    slot_label: str | None = None
    flags: tuple[str, ...] = ()


class PageClassification(AutoScreenModel):
    """Stage 1 verdict for one page, before pages are grouped into documents."""

    file_id: str
    page: int = Field(ge=1)
    doc_type: DocType
    confidence: float = Field(ge=0.0, le=1.0)
    base_score: float  # winner's score without metadata hints (the threshold test uses this)
    margin: float  # winner's total score minus the runner-up's
    ocr_quality: float = Field(ge=0.0, le=1.0)  # the Q factor of the confidence formula
    candidates: tuple[DocCandidate, ...] = ()  # best first; kept for UNKNOWN pages too
    evidence: tuple[ClassifierEvidence, ...] = ()


class Inventory(AutoScreenModel):
    applicant_id: str
    required: dict[str, InventoryStatus]  # requirement name -> status
    extras: tuple[str, ...] = ()  # doc_ids
    unknowns: tuple[str, ...] = ()  # doc_ids
    issues: tuple[Issue, ...] = ()


class Stage1Result(AutoScreenModel):
    """Everything Stage 1 produces for one route, in IngestResult applicant and file order."""

    route: Route
    announcement_id: str | None = None
    pages: tuple[PageClassification, ...] = ()
    documents: tuple[Document, ...] = ()
    inventories: tuple[Inventory, ...] = ()
    issues: tuple[Issue, ...] = ()  # run-level issues
    lexicon_status: str = ""


# ---------------------------------------------------------------------------
# Stage 2
# ---------------------------------------------------------------------------


class FieldValue(AutoScreenModel):
    field: str
    raw: str
    # Normalized value. Dates are ISO "YYYY-MM-DD" strings so JSON round-trips exactly.
    value: str | float | int | bool | None
    unit: str | None = None
    scale: str | None = None
    doc_id: str
    page: int | None = None
    bbox: BBox | None = None
    pattern_id: str
    confidence: float = Field(ge=0.0, le=1.0)
    status: FieldStatus = FieldStatus.OK
    rejected_candidates: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


class DegreeFacts(AutoScreenModel):
    level: DegreeLevel
    title: FieldValue | None = None
    major: FieldValue | None = None
    field_code: str | None = None
    institution: FieldValue | None = None
    country: FieldValue | None = None
    award_date: FieldValue | None = None
    gpa_raw: FieldValue | None = None
    gpa_scale: str | None = None
    gpa_4: float | None = None  # only set via an approved conversion table
    has_equivalency: bool = False
    supporting_docs: tuple[str, ...] = ()  # doc_ids


class EnglishFacts(AutoScreenModel):
    test: str  # IELTS | TOEFL
    overall: FieldValue | None = None
    sections: dict[str, FieldValue] = Field(default_factory=dict)
    test_date: FieldValue | None = None
    is_ukvi: bool | None = None
    module: str | None = None
    doc_id: str


class Identity(AutoScreenModel):
    names: tuple[FieldValue, ...] = ()
    civil_id: FieldValue | None = None
    dob: FieldValue | None = None
    nationality: FieldValue | None = None


class EmploymentFacts(AutoScreenModel):
    """Weak evidence only (CV mentions)."""

    current_employer: FieldValue | None = None
    current_position: FieldValue | None = None
    unit_or_branch: FieldValue | None = None
    study_leave_or_secondment_mentions: tuple[FieldValue, ...] = ()


class RegisterChecks(AutoScreenModel):
    english_agrees: bool | None = None
    civil_id_agrees: bool | None = None
    notes: tuple[str, ...] = ()


class ApplicantFacts(AutoScreenModel):
    applicant_id: str
    identity: Identity = Field(default_factory=Identity)
    degrees: tuple[DegreeFacts, ...] = ()
    english: tuple[EnglishFacts, ...] = ()
    employment: EmploymentFacts = Field(default_factory=EmploymentFacts)
    register_checks: RegisterChecks = Field(default_factory=RegisterChecks)
    conflicts: tuple[Conflict, ...] = ()


# ---------------------------------------------------------------------------
# Stage 3
# ---------------------------------------------------------------------------


class RuleResult(AutoScreenModel):
    rule_id: str
    status: RuleStatus
    reason: str
    evidence: tuple[EvidenceRef, ...] = ()
    params_used: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(ge=0.0, le=1.0)


class Screening(AutoScreenModel):
    applicant_id: str
    classification: Classification
    summary_reason: str
    rule_results: tuple[RuleResult, ...] = ()
    blocking_issues: tuple[Issue, ...] = ()


# ---------------------------------------------------------------------------
# Stage 4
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
    tesseract_version: str | None = None
    tesseract_languages: tuple[str, ...] = ()
    ocr_settings: dict[str, Any] = Field(default_factory=dict)
    input_fingerprint: tuple[str, ...] = ()  # sorted file hashes
    counts_by_classification: dict[str, int] = Field(default_factory=dict)
