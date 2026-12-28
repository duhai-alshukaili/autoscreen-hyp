"""The model client against a fake server."""

import base64
import io
import json
import logging
import re
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from pydantic import BaseModel, ConfigDict

from autoscreen.llm import guard
from autoscreen.llm.client import OllamaClient, OllamaSetupError, ServerUnreachable
from autoscreen.llm.prompts import Prompt, load_reading_prompt, load_transcribe_prompt
from autoscreen.models import (
    FailureKind,
    FieldsRead,
    PageValues,
    ReadFailure,
    ReadOutcome,
    TextRead,
)
from autoscreen.settings import Settings
from tests.unit.fake_ollama import FakeOllama, answer

QWEN, GEMMA = "qwen3-vl:8b-instruct", "gemma4:e2b"
PROMPT = Prompt("PROMPT-TEST", "1", "Read this page.")
SECRET = "SALIM-SECRET-99000101"
GOOD = answer('{"name": "x"}')
CUT = answer('{"name": "x', "length")


class Tiny(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None


@pytest.fixture
def fake() -> Iterator[FakeOllama]:
    with FakeOllama() as server:
        yield server


def _with(settings: Settings, section: str = "ollama", **changes: Any) -> Settings:
    part = getattr(settings, section).model_copy(update=changes)
    return settings.model_copy(update={section: part})


@pytest.fixture
def cfg(fake: FakeOllama, settings: Settings) -> Settings:
    return _with(settings, base_url=fake.url)


@pytest.fixture
def client(cfg: Settings, tmp_path: Path) -> Iterator[OllamaClient]:
    with OllamaClient(cfg, tmp_path) as c:
        yield c


def _png(size: tuple[int, int] = (2000, 1000)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, "PNG")
    return out.getvalue()


def _sent_size(chat: dict[str, Any]) -> tuple[int, int]:
    data = base64.b64decode(chat["messages"][0]["images"][0])
    return Image.open(io.BytesIO(data)).size


# --- requests ---------------------------------------------------------------


def test_field_request(client: OllamaClient, fake: FakeOllama) -> None:
    fake.replies = [GOOD]
    png = _png()
    got = client.read_fields(PROMPT, Tiny, png, model=QWEN)
    assert isinstance(got, FieldsRead)
    assert got.values == Tiny(name="x")
    assert got.calls[0].outcome is ReadOutcome.OK
    assert got.calls[0].digest == f"digest-{QWEN}"
    (chat,) = fake.chats
    assert chat["messages"] == [
        {"role": "user", "content": PROMPT.text, "images": [base64.b64encode(png).decode()]}
    ]
    assert chat["format"] == Tiny.model_json_schema()
    assert chat["stream"] is False
    assert chat["options"] == {"temperature": 0, "seed": 1, "num_ctx": 8192, "num_predict": 2048}
    assert "think" not in chat  # this model does not list it


def test_thinking_is_turned_off(client: OllamaClient, fake: FakeOllama) -> None:
    fake.replies = [GOOD]
    client.read_fields(PROMPT, Tiny, model=GEMMA)
    assert fake.chats[0]["think"] is False
    assert "images" not in fake.chats[0]["messages"][0]


def test_text_request(client: OllamaClient, fake: FakeOllama, repo_root: Path) -> None:
    fake.replies = [answer("<think>\n</think>\n سطر \n")]
    prompt = load_transcribe_prompt(repo_root / "config/prompts")
    got = client.read_text(_png(), prompt)
    assert isinstance(got, TextRead)
    assert got.text == "سطر"
    (chat,) = fake.chats
    assert chat["model"] == "nuqta-ocr"
    assert chat["think"] is False
    assert "format" not in chat
    assert chat["options"]["repeat_penalty"] == 1.0
    assert chat["options"]["num_predict"] == 4096


# --- failures ---------------------------------------------------------------


def _failed(got: object, kind: FailureKind, attempts: int) -> ReadFailure:
    assert isinstance(got, ReadFailure)
    assert (got.kind, len(got.calls)) == (kind, attempts)
    assert all(c.outcome is ReadOutcome.READ_FAILED for c in got.calls)
    return got


def test_cut_off_retries_smaller(client: OllamaClient, fake: FakeOllama) -> None:
    fake.replies = [CUT, GOOD]
    got = client.read_fields(PROMPT, Tiny, _png(), model=QWEN)
    assert isinstance(got, FieldsRead)
    assert [_sent_size(c) for c in fake.chats] == [(2000, 1000), (1400, 700)]
    assert [c.outcome for c in got.calls] == [ReadOutcome.READ_FAILED, ReadOutcome.OK]


def test_cut_off_twice_fails(client: OllamaClient, fake: FakeOllama) -> None:
    fake.replies = [CUT, CUT]
    _failed(client.read_fields(PROMPT, Tiny, _png(), model=QWEN), FailureKind.CUT_OFF, 2)


def test_cut_off_without_a_larger_image_fails_at_once(
    client: OllamaClient, fake: FakeOllama
) -> None:
    fake.replies = [CUT, CUT]
    _failed(client.read_fields(PROMPT, Tiny, model=QWEN), FailureKind.CUT_OFF, 1)
    _failed(client.read_fields(PROMPT, Tiny, _png((900, 900)), model=QWEN), FailureKind.CUT_OFF, 1)


BAD_ANSWERS = {
    "not_json": SECRET,
    "missing_key": "{}",
    "extra_key": json.dumps({"name": None, SECRET: 1}),
    "wrong_type": json.dumps({"name": [SECRET]}),
}


@pytest.mark.parametrize("case", BAD_ANSWERS)
def test_schema_ignored(
    case: str, client: OllamaClient, fake: FakeOllama, caplog: pytest.LogCaptureFixture
) -> None:
    fake.replies = [answer(BAD_ANSWERS[case])] * 2
    with caplog.at_level(logging.DEBUG):
        got = client.read_fields(PROMPT, Tiny, _png(), model=QWEN)
    failure = _failed(got, FailureKind.SCHEMA_IGNORED, 2)
    assert SECRET not in failure.detail + caplog.text


def test_schema_ignored_then_followed(client: OllamaClient, fake: FakeOllama) -> None:
    fake.replies = [answer("{}"), GOOD]
    assert isinstance(client.read_fields(PROMPT, Tiny, model=QWEN), FieldsRead)


@pytest.mark.parametrize(
    "reply",
    [(500, {"error": SECRET}), (302, ""), (200, "not json"), (200, {"error": "x"})],
    ids=["http_500", "redirect", "not_json", "error_body"],
)
def test_model_error_retries_once_and_is_not_cached(
    reply: Any, client: OllamaClient, fake: FakeOllama
) -> None:
    fake.replies = [reply, reply, GOOD]
    failure = _failed(client.read_fields(PROMPT, Tiny, model=QWEN), FailureKind.MODEL_ERROR, 2)
    assert SECRET not in failure.detail
    assert isinstance(client.read_fields(PROMPT, Tiny, model=QWEN), FieldsRead)  # asked again


def test_slow_answer_is_a_model_error(cfg: Settings, fake: FakeOllama, tmp_path: Path) -> None:
    fake.replies = ["hang", GOOD]
    with OllamaClient(_with(cfg, timeout_seconds=0.3), tmp_path) as client:
        got = client.read_fields(PROMPT, Tiny, model=QWEN)
    assert isinstance(got, FieldsRead)
    assert len(got.calls) == 2


@pytest.mark.parametrize(
    ("reply", "kind"),
    [(answer("abc", "length"), FailureKind.CUT_OFF), (answer(" \n"), FailureKind.EMPTY)],
)
def test_transcription_failure_is_left_to_the_caller(
    reply: Any, kind: FailureKind, client: OllamaClient, fake: FakeOllama
) -> None:
    fake.replies = [reply]
    _failed(client.read_text(_png(), PROMPT), kind, 1)


def test_dropped_connection_stops_and_a_rerun_resumes(
    cfg: Settings, fake: FakeOllama, tmp_path: Path
) -> None:
    fake.replies = [GOOD, "drop"]
    with OllamaClient(cfg, tmp_path) as client:
        client.read_fields(PROMPT, Tiny, _png(), model=QWEN)
        with pytest.raises(ServerUnreachable):
            client.read_fields(PROMPT, Tiny, _png((1500, 9)), model=QWEN)
    fake.replies = [GOOD]
    with OllamaClient(cfg, tmp_path) as client:
        client.read_fields(PROMPT, Tiny, _png(), model=QWEN)
        client.read_fields(PROMPT, Tiny, _png((1500, 9)), model=QWEN)
        assert (client.cache_hits, client.model_calls) == (1, 1)


def test_unreachable_server(settings: Settings, tmp_path: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
        with pytest.raises(ServerUnreachable):
            OllamaClient(_with(settings, base_url=url), tmp_path)


# --- cache ------------------------------------------------------------------


def test_warm_cache_gives_the_same_result_without_calls(
    cfg: Settings, fake: FakeOllama, tmp_path: Path
) -> None:
    fake.replies = [CUT, GOOD, CUT, CUT, answer("text")]

    def run() -> tuple[list[str], int]:
        with OllamaClient(cfg, tmp_path) as c:
            results = [
                c.read_fields(PROMPT, Tiny, _png(), model=QWEN),  # good on the retry
                c.read_fields(PROMPT, Tiny, _png(), model=GEMMA),  # fails twice
                c.read_text(_png(), PROMPT),
            ]
            return [r.to_json() for r in results], c.model_calls

    first, calls = run()
    assert calls == 5
    assert run() == (first, 0)


def test_anything_that_changes_the_answer_changes_the_key(
    cfg: Settings, fake: FakeOllama, tmp_path: Path
) -> None:
    class Other(Tiny):
        pass

    def key(c: OllamaClient, *args: Any, model: str = QWEN) -> str:
        fake.replies = [GOOD]
        return c.read_fields(*args, model=model).calls[0].cache_key

    with OllamaClient(cfg, tmp_path) as c:
        keys = [
            key(c, PROMPT, Tiny, _png()),
            key(c, PROMPT, Tiny, _png((5, 5))),
            key(c, PROMPT, Tiny),
            key(c, Prompt("PROMPT-TEST", "1", "Other"), Tiny, _png()),
            key(c, PROMPT, Other, _png()),
            key(c, PROMPT, Tiny, _png(), model=GEMMA),
        ]
    with OllamaClient(_with(cfg, seed=2), tmp_path) as c:
        keys.append(key(c, PROMPT, Tiny, _png()))
    fake.tag_extra[QWEN] = {"digest": "updated"}
    with OllamaClient(cfg, tmp_path) as c:
        keys.append(key(c, PROMPT, Tiny, _png()))
    assert len(set(keys)) == len(keys)


def test_damaged_cache_entry_is_read_again(cfg: Settings, fake: FakeOllama, tmp_path: Path) -> None:
    fake.replies = [GOOD, GOOD]
    with OllamaClient(cfg, tmp_path) as c:
        c.read_fields(PROMPT, Tiny, model=QWEN)
        (entry,) = (tmp_path / "llm").rglob("*.json")
        entry.write_text("{", encoding="utf-8")
        assert isinstance(c.read_fields(PROMPT, Tiny, model=QWEN), FieldsRead)
        assert c.model_calls == 2


# --- guard and startup ------------------------------------------------------


def _resolves_to(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> None:
    found = [(0, 0, 0, "", (a, 0)) for a in addresses]
    monkeypatch.setattr(guard.socket, "getaddrinfo", lambda *_, **__: found)


@pytest.mark.parametrize(
    "addresses",
    [
        ["8.8.8.8"],
        ["192.168.0.161", "8.8.8.8"],
        ["172.32.0.1"],
        ["100.64.0.1"],
        ["0.0.0.0"],
        ["169.254.169.254"],
        ["2001:4860:4860::8888"],
        ["::ffff:8.8.8.8"],
        [],
    ],
)
def test_public_address_refused_before_any_request(
    addresses: list[str],
    cfg: Settings,
    fake: FakeOllama,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _resolves_to(monkeypatch, *addresses)
    with pytest.raises(OllamaSetupError, match="local network"):
        OllamaClient(cfg, tmp_path)
    assert fake.paths == []


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.1.2.3", "172.31.0.1", "192.168.0.161", "::1", "fd00::1"]
)
def test_local_address_accepted(address: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _resolves_to(monkeypatch, address)
    guard.check_address("http://server:11434")


@pytest.mark.parametrize("extra", [{"remote_host": "https://ollama.com"}, {"remote_model": "x"}])
def test_model_run_elsewhere_refused(
    extra: dict[str, str], cfg: Settings, fake: FakeOllama, tmp_path: Path
) -> None:
    fake.tag_extra[GEMMA] = extra
    with pytest.raises(OllamaSetupError, match="cloud"):
        OllamaClient(cfg, tmp_path)
    assert fake.chats == []


def test_cloud_name_refused(cfg: Settings, fake: FakeOllama, tmp_path: Path) -> None:
    fake.capabilities["gemma4:31b-cloud"] = ["vision"]  # model_copy skips the settings check
    with pytest.raises(OllamaSetupError, match="cloud"):
        OllamaClient(_with(cfg, "models", second_reader="gemma4:31b-cloud"), tmp_path)


@pytest.mark.parametrize(
    ("version", "accepted"),
    [("0.34.0", False), ("0.9.9", False), ("dev", False), ("0.34.1", True), ("0.100.0-rc1", True)],
)
def test_version_check(
    version: str, accepted: bool, cfg: Settings, fake: FakeOllama, tmp_path: Path
) -> None:
    fake.version = version
    if accepted:
        with OllamaClient(cfg, tmp_path) as c:
            assert c.server_version == version
        return
    with pytest.raises(OllamaSetupError, match="version|too old"):
        OllamaClient(cfg, tmp_path)


@pytest.mark.parametrize("model", [QWEN, GEMMA, "nuqta-ocr:latest"])
def test_model_without_vision_or_missing(
    model: str, cfg: Settings, fake: FakeOllama, tmp_path: Path
) -> None:
    fake.capabilities[model] = ["completion"]
    with pytest.raises(OllamaSetupError, match="vision"):
        OllamaClient(cfg, tmp_path)
    del fake.capabilities[model]
    with pytest.raises(OllamaSetupError, match="not installed"):
        OllamaClient(cfg, tmp_path)


def test_field_reader_needs_no_vision(cfg: Settings, fake: FakeOllama, tmp_path: Path) -> None:
    fake.capabilities["text:1b"] = ["completion"]
    with OllamaClient(_with(cfg, "models", arabic_field_reader="text:1b"), tmp_path) as c:
        assert c.digests["text:1b"] == "digest-text:1b"
        with pytest.raises(OllamaSetupError, match="not checked"):
            c.read_fields(PROMPT, Tiny, model="other")


def test_system_proxy_is_ignored(
    cfg: Settings, fake: FakeOllama, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    with OllamaClient(cfg, tmp_path):
        assert "/api/version" in fake.paths


def test_only_the_client_talks_to_a_server(repo_root: Path) -> None:
    src = repo_root / "src/autoscreen"
    users = [
        p.name
        for p in src.rglob("*.py")
        if any(f"import {m}" in p.read_text(encoding="utf-8") for m in ("httpx", "requests"))
    ]
    assert users == ["client.py"]


# --- prompts ----------------------------------------------------------------


def test_reading_prompt(repo_root: Path) -> None:
    folder = repo_root / "config/prompts"
    prompt = load_reading_prompt("read_image.md", PageValues, folder)
    assert (prompt.id, prompt.version) == ("PROMPT-READ-IMAGE", "3")
    assert "<!--" not in prompt.text
    rules = (folder / "_shared_rules.md").read_text(encoding="utf-8").strip()
    assert prompt.text.startswith("You are reading one page")
    assert rules in prompt.text
    schema = prompt.text.split("schema:\n")[-1]
    assert json.loads(schema) == PageValues.model_json_schema()
    # The rules speak of fields by the names the schema gives them.
    named = set(re.findall(r"`([a-z_]+)`", rules))
    assert named and all(f'"{name}"' in schema for name in named)


def test_transcribe_prompt_is_sent_as_it_is(repo_root: Path) -> None:
    folder = repo_root / "config/prompts"
    prompt = load_transcribe_prompt(folder)
    assert prompt.text.encode() == (folder / "transcribe.txt").read_bytes()


def test_prompt_without_header_refused(tmp_path: Path) -> None:
    (tmp_path / "p.md").write_text("Read.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="id and version"):
        load_reading_prompt("p.md", Tiny, tmp_path)


def test_a_request_that_does_not_fit_is_refused_and_never_shortened(
    client: OllamaClient, fake: FakeOllama
) -> None:
    # Checked on Ollama 0.40.16: without truncate=false it answered from 4,099 of 11,228 tokens.
    fake.replies = [(400, {"error": "exceeds the available context size"})] * 2
    got = client.read_fields(PROMPT, Tiny, model=GEMMA)
    assert isinstance(got, ReadFailure) and got.kind is FailureKind.MODEL_ERROR
    assert all(c["truncate"] is False and c["shift"] is False for c in fake.chats)
