"""The real Ollama server, on made-up documents only. Run with ``pytest -m ollama``.

This checks that requests work and measures time. It does not score what the models read.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

from autoscreen.llm.client import OllamaClient, ServerUnreachable
from autoscreen.llm.prompts import load_reading_prompt, load_transcribe_prompt
from autoscreen.models import FieldsRead, PageImage, PageValues, ReadFailure, TextRead
from autoscreen.settings import Settings
from tests.conftest import APPLICANTS, FIXTURES, REPO_ROOT, render_many

pytestmark = pytest.mark.ollama

PROMPTS = REPO_ROOT / "config" / "prompts"
ARABIC = {"arabic_certificate_both_calendars", "sideways_certificate"}
Result = TextRead | FieldsRead[PageValues] | ReadFailure


@dataclass(frozen=True)
class Sample:
    name: str
    page: PageImage


@dataclass(frozen=True)
class Run:
    results: list[tuple[str, str, Result]]  # role, page name, result
    model_calls: int


@pytest.fixture(scope="module")
def samples(settings: Settings, page_cache: Path) -> list[Sample]:
    """Every page of the documents listed in SETUP.md, Phase 1."""
    labels: dict[str, Any] = yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))
    tagged = [
        (f["scenarios"][0], APPLICANTS / a["route"] / a["folder"] / f["file"])
        for a in labels["applicants"]
        for f in a["files"]
        if f.get("scenarios")
    ]

    tagged.sort()
    out = []
    done = render_many([path for _, path in tagged], settings, page_cache)
    for (name, _), rendered in zip(tagged, done, strict=True):
        many = len(rendered.pages) > 1
        out += [Sample(f"{name} p{p.page}" if many else name, p) for p in rendered.pages]
    return out


def _run(settings: Settings, samples: list[Sample], pages: Path, cache: Path) -> Run:
    """In rounds, so that each model is loaded once."""
    reading = load_reading_prompt("read_image.md", PageValues, PROMPTS)
    transcribe = load_transcribe_prompt(PROMPTS)
    results: list[tuple[str, str, Result]] = []
    with OllamaClient(settings, cache) as client:

        def read(role: str, model: str) -> None:
            for s in samples:
                png = (pages / s.page.png_paths.reader).read_bytes()
                got = client.read_fields(reading, PageValues, png, model=model)
                results.append((role, s.name, got))

        read("first reader", settings.models.first_reader)
        for s in samples:
            if s.name in ARABIC:
                png = (pages / s.page.png_paths.transcriber).read_bytes()
                results.append(("transcriber", s.name, client.read_text(png, transcribe)))
        read("second reader", settings.models.second_reader)
        return Run(results, client.model_calls)


@pytest.fixture(scope="module")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("answers")  # empty, so the times are real


@pytest.fixture(scope="module")
def first_run(
    settings: Settings,
    samples: list[Sample],
    page_cache: Path,
    cache: Path,
    timings: list[tuple[str, ...]],
) -> Run:
    try:
        run = _run(settings, samples, page_cache, cache)
    except ServerUnreachable as error:
        pytest.skip(str(error))
    timings.append(("role", "page", "seconds", "load", "tokens in", "tokens out", "outcome"))
    for role, name, result in run.results:
        for n, call in enumerate(result.calls, start=1):
            reply = json.loads(call.raw_response or "{}")
            load = reply.get("load_duration", 0) / 1e9
            timings.append(
                (
                    role,
                    name if n == 1 else f"{name} (retry)",
                    f"{call.seconds - load:.1f}",
                    f"{load:.1f}",
                    str(reply.get("prompt_eval_count", "?")),
                    str(reply.get("eval_count", "?")),
                    call.outcome.value,
                )
            )
    return run


def test_every_page_is_read(first_run: Run) -> None:
    failed = [
        (r, n, x.kind, x.detail) for r, n, x in first_run.results if isinstance(x, ReadFailure)
    ]
    assert failed == []


def test_page_and_answer_fit_the_context(first_run: Run, settings: Settings) -> None:
    for role, name, result in first_run.results:
        for call in result.calls:
            used = json.loads(call.raw_response).get("prompt_eval_count", 0)
            assert used + call.options["num_predict"] <= settings.ollama.num_ctx, (role, name)


def test_second_run_makes_no_model_calls(
    first_run: Run, settings: Settings, samples: list[Sample], page_cache: Path, cache: Path
) -> None:
    assert first_run.model_calls >= len(first_run.results)
    again = _run(settings, samples, page_cache, cache)
    assert again.model_calls == 0
    assert [r.to_json() for *_, r in again.results] == [r.to_json() for *_, r in first_run.results]
