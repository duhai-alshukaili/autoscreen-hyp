"""Raw model responses on disk. Reproducible runs rest on this. It holds applicant data."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError

from autoscreen.models import AutoScreenModel

log = logging.getLogger(__name__)


class CachedResponse(AutoScreenModel):
    raw_response: str
    seconds: float = Field(ge=0)


def cache_key(parts: Mapping[str, Any]) -> str:
    text = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ResponseCache:
    def __init__(self, cache_root: Path) -> None:
        self._root = cache_root / "llm"

    def _path(self, key: str) -> Path:
        return self._root / key[:2] / f"{key}.json"

    def get(self, key: str) -> CachedResponse | None:
        try:
            return CachedResponse.model_validate_json(self._path(key).read_bytes())
        except FileNotFoundError:
            return None
        except ValidationError:
            log.warning("damaged cache entry %s; asking the model again", key[:12])
            return None

    def put(self, key: str, entry: CachedResponse) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(entry.to_json(), encoding="utf-8")
        os.replace(tmp, path)
