"""The model client: the only code that talks to Ollama.

Spec: docs/specs/llm-client.md. Creating an OllamaClient runs every startup check, so no request
can carry a page before the server and the models have been accepted. Log messages and failure
details name models, fields and codes, never anything read from a page.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import time
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any, Self, TypeVar

import httpx
from PIL import Image
from pydantic import BaseModel, ValidationError

from autoscreen.llm.cache import CachedResponse, ResponseCache, cache_key
from autoscreen.llm.guard import OllamaSetupError, check_address, check_not_cloud
from autoscreen.llm.prompts import Prompt
from autoscreen.models import (
    FailureKind,
    FieldsRead,
    ModelCall,
    ReadFailure,
    ReadOutcome,
    TextRead,
)
from autoscreen.settings import Settings

__all__ = ["OllamaClient", "OllamaSetupError", "ServerUnreachable"]

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

MAX_ATTEMPTS = 2  # the spec allows one retry
_EMPTY_THINKING = re.compile(r"<think>\s*</think>")


class ServerUnreachable(RuntimeError):
    """The connection failed. Stops the run; finished pages are cached, so a rerun resumes."""


class _Failed(Exception):
    """One attempt failed."""

    def __init__(self, kind: FailureKind, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


def _version(text: str) -> tuple[int, ...]:
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", text)
    if match is None:
        raise OllamaSetupError(f"the server reports an unknown version: {text[:40]!r}")
    return tuple(int(part) for part in match.groups())


def _full_name(name: str) -> str:
    """Ollama lists a model without a tag as ``name:latest``."""
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


class OllamaClient:
    def __init__(self, settings: Settings, cache_root: Path) -> None:
        self._cfg = settings.ollama
        self._models = settings.models
        self._retry_edge = settings.image.retry_long_edge_px
        self._cache = ResponseCache(cache_root)
        self.server_version = ""
        self.digests: dict[str, str] = {}  # configured model name -> digest
        self._thinks: dict[str, bool] = {}
        self.model_calls = 0
        self.cache_hits = 0
        check_address(self._cfg.base_url)
        self._http = httpx.Client(
            base_url=self._cfg.base_url,
            timeout=httpx.Timeout(
                self._cfg.timeout_seconds, connect=self._cfg.connect_timeout_seconds
            ),
            trust_env=False,  # never through a system proxy
            follow_redirects=False,  # a redirect could lead off the local network
        )
        try:
            self._check_server()
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    # --- startup ------------------------------------------------------------

    def _check_server(self) -> None:
        self.server_version = str(self._ask("GET", "/api/version").get("version", ""))
        if _version(self.server_version) < _version(self._cfg.min_version):
            raise OllamaSetupError(
                f"Ollama {self.server_version} is too old; update it to {self._cfg.min_version} "
                "or later"
            )
        tags = {
            str(t.get("name", "")).casefold(): t for t in self._ask("GET", "/api/tags")["models"]
        }
        must_see = {
            self._models.first_reader,
            self._models.second_reader,
            self._models.arabic_transcriber,
        }
        for name in sorted(must_see | {self._models.arabic_field_reader}):
            tag = tags.get(_full_name(name).casefold())
            if tag is None:
                raise OllamaSetupError(f"model {name} is not installed on the server")
            check_not_cloud(name, tag)
            shown = self._ask("POST", "/api/show", {"model": name})
            check_not_cloud(name, shown)
            abilities = shown.get("capabilities") or []
            if name in must_see and "vision" not in abilities:
                raise OllamaSetupError(f"model {name} cannot read images (no vision capability)")
            if not tag.get("digest"):
                raise OllamaSetupError(f"the server gives no digest for model {name}")
            self._thinks[name] = "thinking" in abilities
            self.digests[name] = str(tag["digest"])

    def _ask(self, method: str, path: str, body: Mapping[str, Any] | None = None) -> dict[str, Any]:
        try:
            reply = self._http.request(method, path, json=body)
        except httpx.TransportError as error:
            raise ServerUnreachable(
                f"cannot reach Ollama at {self._cfg.base_url} ({type(error).__name__})"
            ) from error
        try:
            data = reply.json() if reply.status_code == 200 else None
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise OllamaSetupError(f"unexpected answer to {path} (HTTP {reply.status_code})")
        return data

    # --- reading ------------------------------------------------------------

    def read_text(self, image: bytes, prompt: Prompt) -> TextRead | ReadFailure:
        """Transcribe one page image. A cut-off or empty answer is returned as a failure at once:
        the caller retries at the image's native size (01-first-reading.md, step 1.4)."""
        options = {"num_predict": self._cfg.num_predict_transcriber, "repeat_penalty": 1.0}
        calls: list[ModelCall] = []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                content = self._attempt(
                    self._models.arabic_transcriber, prompt, image, None, options, attempt, calls
                )
                text = _EMPTY_THINKING.sub("", content).strip()
                if not text:
                    raise _Failed(FailureKind.EMPTY, "no text returned")
                calls[-1] = _succeeded(calls[-1])
                return TextRead(text=text, calls=tuple(calls))
            except _Failed as failed:
                failure = failed
                if failed.kind is not FailureKind.MODEL_ERROR:
                    break
        return self._give_up(failure, calls)

    def read_fields(
        self, prompt: Prompt, schema: type[T], image: bytes | None = None, *, model: str
    ) -> FieldsRead[T] | ReadFailure:
        """Ask ``model`` for values that follow ``schema``, which the prompt also states."""
        options = {"num_predict": self._cfg.num_predict_reader}
        json_schema = schema.model_json_schema()
        calls: list[ModelCall] = []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                content = self._attempt(model, prompt, image, json_schema, options, attempt, calls)
                values = _validate(schema, content)
                calls[-1] = _succeeded(calls[-1])
                return FieldsRead[T](values=values, calls=tuple(calls))
            except _Failed as failed:
                failure = failed
                if failed.kind is FailureKind.CUT_OFF:
                    image = _smaller(image, self._retry_edge)
                    if image is None:  # nothing to shrink, and the same request would fail again
                        break
        return self._give_up(failure, calls)

    def _give_up(self, failed: _Failed, calls: list[ModelCall]) -> ReadFailure:
        log.warning("%s: read failed (%s)", calls[-1].model, failed.kind.value)
        return ReadFailure(kind=failed.kind, detail=failed.detail, calls=tuple(calls))

    def _attempt(
        self,
        model: str,
        prompt: Prompt,
        image: bytes | None,
        schema: dict[str, Any] | None,
        extra_options: Mapping[str, Any],
        attempt: int,
        calls: list[ModelCall],
    ) -> str:
        """One request, or its cached answer. Adds a ModelCall and returns the answer's text."""
        if model not in self.digests:
            raise OllamaSetupError(f"model {model} was not checked at startup")
        options = {
            "temperature": 0,
            "seed": self._cfg.seed,
            "num_ctx": self._cfg.num_ctx,
            **extra_options,
        }
        message: dict[str, Any] = {"role": "user", "content": prompt.text}
        if image is not None:
            message["images"] = [base64.b64encode(image).decode("ascii")]
        body: dict[str, Any] = {
            "model": model,
            "messages": [message],
            "stream": False,
            "options": options,
            "keep_alive": self._cfg.keep_alive,
            # Otherwise the server drops part of a request that does not fit num_ctx, and answers
            # as if it had read all of it. With this it refuses the request.
            "truncate": False,
            "shift": False,
        }
        if schema is not None:
            body["format"] = schema
        # The transcriber's card asks for think: false whatever the server lists for it.
        if self._thinks[model] or schema is None:
            body["think"] = False
        key = cache_key(
            {
                "digest": self.digests[model],
                "prompt": prompt.text,
                "image": hashlib.sha256(image).hexdigest() if image is not None else None,
                "schema": schema,
                "options": options,
                "think": body.get("think"),
                "truncate": body["truncate"],
                "shift": body["shift"],
                "attempt": attempt,  # otherwise a retry would get the first bad answer back
            }
        )
        failed: _Failed | None = None
        entry = self._cache.get(key)
        if entry is not None:
            self.cache_hits += 1
        else:
            entry, failed = self._send(body)
            if failed is None:
                self._cache.put(key, entry)
        calls.append(
            ModelCall(
                model=model,
                digest=self.digests[model],
                prompt_id=prompt.id,
                prompt_version=prompt.version,
                options=options,
                cache_key=key,
                outcome=ReadOutcome.READ_FAILED,  # until the answer has been accepted
                raw_response=entry.raw_response,
                seconds=entry.seconds,
            )
        )
        if failed is not None:
            raise failed
        reply = json.loads(entry.raw_response)
        if reply.get("done_reason") == "length":
            raise _Failed(FailureKind.CUT_OFF, "the answer was cut off")
        return str(reply["message"]["content"])

    def _send(self, body: dict[str, Any]) -> tuple[CachedResponse, _Failed | None]:
        """Only a complete answer comes back without a failure, and only that may be cached."""
        self.model_calls += 1
        start = time.monotonic()
        raw, problem = "", ""
        try:
            reply = self._http.post("/api/chat", json=body)
            raw = reply.text
            if reply.status_code != 200:
                problem = f"HTTP {reply.status_code}"
            elif not _is_answer(raw):
                problem = "the server's reply was not a chat answer"
        except httpx.ConnectTimeout as error:
            raise ServerUnreachable("the connection to Ollama timed out") from error
        except httpx.TimeoutException:
            problem = "no answer within ollama.timeout_seconds"
        except httpx.TransportError as error:
            raise ServerUnreachable(
                f"the connection to Ollama failed ({type(error).__name__})"
            ) from error
        entry = CachedResponse(raw_response=raw, seconds=round(time.monotonic() - start, 3))
        log.info("%s: %.1f s%s", body["model"], entry.seconds, f" ({problem})" if problem else "")
        return entry, _Failed(FailureKind.MODEL_ERROR, problem) if problem else None


def _succeeded(call: ModelCall) -> ModelCall:
    return call.model_copy(update={"outcome": ReadOutcome.OK})


def _is_answer(raw: str) -> bool:
    try:
        reply = json.loads(raw)
        return reply["done"] is True and isinstance(reply["message"]["content"], str)
    except (ValueError, KeyError, TypeError):
        return False


def _validate(schema: type[T], content: str) -> T:
    try:
        return schema.model_validate_json(content)
    except ValidationError as error:
        # The error's own text quotes the page, so only the places and codes are kept.
        found = error.errors(include_input=False, include_url=False, include_context=False)
        places = sorted({f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['type']}" for e in found})
        # A key the model made up could itself hold page text.
        places = [p for p in places if not p.endswith(": extra_forbidden")] or ["unknown key"]
        detail = "the answer does not follow the schema: " + "; ".join(places[:10])
    raise _Failed(FailureKind.SCHEMA_IGNORED, detail)


def _smaller(image: bytes | None, long_edge: int) -> bytes | None:
    """The same picture with the given long edge, or None if it is not larger than that."""
    if image is None:
        return None
    with Image.open(io.BytesIO(image)) as img:
        if max(img.size) <= long_edge:
            return None
        zoom = long_edge / max(img.size)
        size = (max(1, round(img.width * zoom)), max(1, round(img.height * zoom)))
        out = io.BytesIO()
        img.resize(size, Image.Resampling.LANCZOS).save(out, "PNG")
        return out.getvalue()
