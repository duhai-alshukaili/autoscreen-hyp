"""What the first and the second reading share."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from autoscreen.llm.prompts import (
    DEFAULT_PROMPT_DIR,
    Prompt,
    load_reading_prompt,
    load_transcribe_prompt,
)
from autoscreen.models import (
    FieldsRead,
    Issue,
    ModelCall,
    PageImage,
    PageReading,
    PageValues,
    ReadFailure,
    ReadingRole,
    ReadingRoute,
    ReadOutcome,
    Severity,
)

FieldsResult = FieldsRead[PageValues] | ReadFailure


@dataclass(frozen=True)
class ReadingPrompts:
    image: Prompt
    text: Prompt
    transcribe: Prompt

    @classmethod
    def load(cls, folder: Path = DEFAULT_PROMPT_DIR) -> Self:
        return cls(
            image=load_reading_prompt("read_image.md", PageValues, folder),
            text=load_reading_prompt("read_text.md", PageValues, folder),
            transcribe=load_transcribe_prompt(folder),
        )


@dataclass(frozen=True)
class PageFailure:
    """One page that could not be read in one role."""

    file_id: str
    page: int
    role: ReadingRole
    failure: ReadFailure


def failure_issue(failed: PageFailure, applicant_id: str | None) -> Issue:
    return Issue(
        applicant_id=applicant_id,
        stage=2 if failed.role is ReadingRole.SECOND else 1,
        code="read_failed",
        message=f"{failed.file_id} page {failed.page}, {failed.role.value} reading: "
        f"{failed.failure.kind.value} ({failed.failure.detail})",
        severity=Severity.WARN,
    )


def make_reading(
    page: PageImage,
    role: ReadingRole,
    route: ReadingRoute,
    result: FieldsResult,
    earlier_calls: Sequence[ModelCall] = (),
) -> PageReading:
    calls = (*earlier_calls, *result.calls)
    done = isinstance(result, FieldsRead)
    return PageReading(
        file_id=page.file_id,
        page=page.page,
        role=role,
        route=route,
        models=dict(sorted({c.model: c.digest for c in calls}.items())),
        prompt_versions=dict(sorted({c.prompt_id: c.prompt_version for c in calls}.items())),
        values=result.values if isinstance(result, FieldsRead) else None,
        outcome=ReadOutcome.OK if done else ReadOutcome.READ_FAILED,
    )


def failures_of(
    results: Iterable[tuple[PageImage, ReadingRole, FieldsResult]],
) -> tuple[PageFailure, ...]:
    return tuple(
        PageFailure(page.file_id, page.page, role, result)
        for page, role, result in results
        if isinstance(result, ReadFailure)
    )
