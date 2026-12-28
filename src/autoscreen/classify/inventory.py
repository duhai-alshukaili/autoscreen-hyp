"""Compare the documents found with the announcement's checklist."""

from __future__ import annotations

from collections.abc import Sequence

from autoscreen.announcement import Requirement
from autoscreen.classify.documents import LEVEL_UNCONFIRMED, MISFILED, MULTI, TYPE_UNCONFIRMED
from autoscreen.models import (
    DocType,
    Document,
    Inventory,
    InventoryStatus,
    Issue,
    JobType,
    Severity,
)

_NO_TYPE = {DocType.UNKNOWN, DocType.UNREADABLE}
_UNSURE = {TYPE_UNCONFIRMED, LEVEL_UNCONFIRMED}
_FLAGS = {
    MISFILED: "is not what its upload slot is for",
    MULTI: "belongs to a file that holds several documents",
}


def _without_level(kind: DocType) -> DocType:
    """BACHELOR_CERT as a page type, for a certificate whose level is not confirmed."""
    if kind.value.endswith("_CERT") and kind is not DocType.OTHER_CERT:
        return DocType.DEGREE_CERTIFICATE
    return DocType.TRANSCRIPT if kind.value.endswith("_TRANSCRIPT") else kind


def _status(need: Requirement, docs: Sequence[Document]) -> tuple[InventoryStatus, list[Document]]:
    exact = [d for d in docs if d.doc_type in need.any_of]
    if need.accept_equivalency:
        levels = {k.value.split("_")[0] for k in need.any_of}
        exact += [
            d
            for d in docs
            if d.doc_type is DocType.EQUIVALENCY and d.degree_level and d.degree_level in levels
        ]
    sure = [d for d in exact if not _UNSURE & set(d.flags)]
    if sure:
        kinds = [d.doc_type for d in sure]
        twice = len(set(kinds)) < len(kinds)
        return (InventoryStatus.DUPLICATE if twice else InventoryStatus.PRESENT), exact
    loose = {_without_level(k) for k in need.any_of}
    maybe = [*exact, *(d for d in docs if d.doc_type in loose and d not in exact)]
    if maybe:
        return InventoryStatus.PRESENT_LOW_CONFIDENCE, maybe
    return InventoryStatus.MISSING, []


def build_inventory(
    applicant_id: str,
    job_type: JobType | None,
    docs: Sequence[Document],
    needs: Sequence[Requirement],
) -> Inventory:
    """A requirement for some job types applies to all when the job type is unknown."""

    def issue(code: str, severity: Severity, message: str) -> Issue:
        return Issue(
            applicant_id=applicant_id, stage=3, code=code, message=message, severity=severity
        )

    required: dict[str, InventoryStatus] = {}
    used: set[str] = set()
    issues: list[Issue] = []
    unknown = [d for d in docs if d.doc_type in _NO_TYPE]
    for need in needs:
        if need.job_types and job_type is not None and job_type not in need.job_types:
            continue
        status, matched = _status(need, docs)
        required[need.name] = status
        used |= {d.doc_id for d in matched}
        if status is InventoryStatus.MISSING:
            more = " Some documents could not be identified." if unknown else ""
            issues.append(
                issue("missing_document", Severity.WARN, f"No document found: {need.name}.{more}")
            )
        elif status is InventoryStatus.PRESENT_LOW_CONFIDENCE:
            text = f"Only a document of uncertain type was found: {need.name}."
            issues.append(issue("document_unconfirmed", Severity.WARN, text))
    for doc in docs:
        for flag, text in _FLAGS.items():
            if flag in doc.flags:
                issues.append(issue(flag, Severity.WARN, f"{doc.doc_id} {text}."))
    return Inventory(
        applicant_id=applicant_id,
        required=required,
        extras=tuple(d.doc_id for d in docs if d not in unknown and d.doc_id not in used),
        unknowns=tuple(d.doc_id for d in unknown),
        issues=tuple(issues),
    )
