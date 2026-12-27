"""Load the supplied prompts. Their wording is never changed here."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

DEFAULT_PROMPT_DIR = Path("config/prompts")
TRANSCRIBE_ID = "PROMPT-TRANSCRIBE"

_HEADER = re.compile(r"^<!-- id: (?P<id>PROMPT-[A-Z-]+), version (?P<version>\d+)\..*-->$")


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    text: str  # exactly what is sent


def load_transcribe_prompt(folder: Path = DEFAULT_PROMPT_DIR) -> Prompt:
    """The OCR model was tuned on this wording, so it is sent as it is; its hash is the version."""
    data = (folder / "transcribe.txt").read_bytes()
    return Prompt(TRANSCRIBE_ID, hashlib.sha256(data).hexdigest()[:12], data.decode("utf-8"))


def load_reading_prompt(name: str, schema: type[BaseModel], folder: Path) -> Prompt:
    """A reading prompt (for example ``read_image.md``), the shared rules, then the schema."""
    first, _, body = (folder / name).read_text(encoding="utf-8").partition("\n")
    header = _HEADER.match(first.strip())
    if header is None:
        raise ValueError(f"{name}: the first line must hold the prompt's id and version")
    rules = (folder / "_shared_rules.md").read_text(encoding="utf-8")
    schema_text = json.dumps(schema.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
    text = f"{body.strip()}\n\n{rules.strip()}\n\nAnswer with JSON that follows this schema:\n"
    return Prompt(header["id"], header["version"], text + schema_text)


def with_page_text(prompt: Prompt, page_text: str) -> Prompt:
    """Add the text of a page. The markers depend on the text, so no page can fake its own end."""
    mark = hashlib.sha256(page_text.encode("utf-8")).hexdigest()[:12]
    text = (
        f"{prompt.text}\n\n<<<PAGE TEXT {mark}>>>\n{page_text.strip()}\n<<<END PAGE TEXT {mark}>>>"
    )
    return Prompt(prompt.id, prompt.version, text)
