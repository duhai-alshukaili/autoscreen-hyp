"""Run the rules of one announcement for one applicant and classify (docs/specs/04-rules.md)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from autoscreen.announcement import Announcement, Rule, Scope, Weight
from autoscreen.models import (
    ApplicantCheck,
    Classification,
    Confidence,
    FieldValue,
    Issue,
    JobType,
    RuleResult,
    RuleStatus,
    Screening,
    Severity,
)
from autoscreen.rules.checks import CHECKS, Case, read_params
from autoscreen.rules.tables import RuleTables

_WORST_LAST = (Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW, Confidence.CONFLICT)


def screen(done: ApplicantCheck, announcement: Announcement, tables: RuleTables) -> Screening:
    row = done.applicant.register_row
    case = Case(
        facts=done.facts,
        tables=tables,
        doc_types={d.doc_id: d.doc_type for d in done.documents},
        specialization=row.specialization if row else None,
        job_code=row.job_code if row else None,
    )
    job = row.job_type if row else None
    rules = [r for r in announcement.rules if not r.job_types or job in r.job_types]
    results = tuple(apply(rule, case) for rule in rules)
    blocking = [i for i in done.issues if i.severity is Severity.BLOCK]
    if job not in announcement.job_types:
        blocking.append(_no_rule_set(done.applicant.applicant_id, job))
    return classify(done.applicant.applicant_id, rules, results, blocking)


def _no_rule_set(applicant_id: str, job: JobType | None) -> Issue:
    what = f"'{job.value}'" if job else "unknown"
    return Issue(
        applicant_id=applicant_id,
        stage=4,
        code="job_type_without_rules",
        message=f"The register JobType is {what}: this announcement has no rules for it.",
        severity=Severity.BLOCK,
    )


def apply(rule: Rule, case: Case) -> RuleResult:
    if rule.scope is Scope.NOT_ASSESSED or rule.check is None:
        return RuleResult(
            rule_id=rule.id,
            status=RuleStatus.NOT_ASSESSED,
            reason="Documents cannot establish this. The committee checks it.",
        )
    params = read_params(rule.check, rule.params)
    out = CHECKS[rule.check][1](case, params)
    return RuleResult(
        rule_id=rule.id,
        status=out.status,
        reason=out.reason,
        evidence=out.evidence,
        params_used=_params(params),
        confidence=_lowest(out.evidence),
    )


def _params(params: Any) -> dict[str, Any]:
    data: dict[str, Any] = params.model_dump(mode="json")
    return data


def _lowest(evidence: Sequence[FieldValue]) -> Confidence | None:
    return max((v.confidence for v in evidence), key=_WORST_LAST.index, default=None)


def classify(
    applicant_id: str,
    rules: Sequence[Rule],
    results: Sequence[RuleResult],
    blocking: Sequence[Issue],
) -> Screening:
    """A blocking issue comes first: the facts may belong to someone else."""
    full = [
        r
        for rule, r in zip(rules, results, strict=True)
        if rule.scope is Scope.SCREEN and rule.severity is Weight.HARD
    ]
    failed = [r for r in full if r.status is RuleStatus.FAIL]
    unknown = [r for r in full if r.status is not RuleStatus.PASS and r not in failed]
    if blocking:
        verdict = Classification.NEEDS_REVIEW
        why = " ".join(f"{i.code}: {i.message}" for i in blocking)
        if failed:
            why += f" Also failed: {', '.join(r.rule_id for r in failed)}."
    elif failed:
        verdict = Classification.INELIGIBLE
        why = " ".join(f"{r.rule_id} failed: {r.reason}" for r in failed)
    elif unknown or not full:
        verdict = Classification.NEEDS_REVIEW
        why = " ".join(f"{r.rule_id}: {r.reason}" for r in unknown) or "No rules were applied."
    else:
        verdict = Classification.ELIGIBLE
        why = "Every assessed criterion is met. The criteria not assessed remain for the committee."
    return Screening(
        applicant_id=applicant_id,
        classification=verdict,
        summary_reason=f"{verdict.value}: {why}",
        rule_results=tuple(results),
        blocking_issues=tuple(blocking),
    )
