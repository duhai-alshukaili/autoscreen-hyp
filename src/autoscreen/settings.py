"""Load config/settings.yaml into a validated, immutable Settings model.

Unknown and missing keys are errors, so a typo in the YAML fails loudly instead of being ignored.
Loading does no network access: whether the server address is private is checked by the model
client, which resolves it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Self

import yaml
from pydantic import AfterValidator, Field, model_validator

from autoscreen.models import AutoScreenModel, DegreeReading

DEFAULT_SETTINGS_PATH = Path("config/settings.yaml")


def _local_model(name: str) -> str:
    """Refuse Ollama cloud models: applicant pages must stay on the university's server."""
    if name.strip().casefold().endswith("cloud"):
        raise ValueError(f"{name!r} is an Ollama cloud model; only local models are allowed")
    return name


def _degree_field(name: str) -> str:
    if name not in DegreeReading.model_fields:
        raise ValueError(f"{name!r} is not a field of a degree entry")
    return name


ModelName = Annotated[str, Field(min_length=1), AfterValidator(_local_model)]
DegreeField = Annotated[str, AfterValidator(_degree_field)]


class OllamaSettings(AutoScreenModel):
    base_url: str = Field(pattern=r"^https?://[^/\s]+/?$")
    min_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    num_ctx: int = Field(ge=1)
    num_predict_reader: int = Field(ge=1)
    num_predict_transcriber: int = Field(ge=1)
    timeout_seconds: float = Field(gt=0)
    connect_timeout_seconds: float = Field(gt=0)
    keep_alive: str = Field(pattern=r"^\d+[smh]$")
    seed: int

    @model_validator(mode="after")
    def _answer_fits_context(self) -> Self:
        if max(self.num_predict_reader, self.num_predict_transcriber) >= self.num_ctx:
            raise ValueError("num_predict must be smaller than num_ctx, which also holds the page")
        return self


class ModelSettings(AutoScreenModel):
    first_reader: ModelName
    second_reader: ModelName
    arabic_transcriber: ModelName
    arabic_field_reader: ModelName


class ArabicRouteSettings(AutoScreenModel):
    trigger_fields: tuple[DegreeField, ...] = Field(min_length=1)
    first_reader_can_veto: bool
    loop_repeats: int = Field(ge=2)


class OrientationSettings(AutoScreenModel):
    tesseract_min_confidence: float = Field(ge=0)


class ImageSettings(AutoScreenModel):
    reader_long_edge_px: int = Field(ge=1)
    transcriber_pixels: int = Field(ge=1)
    transcriber_retry_max_pixels: int = Field(ge=1)
    small_source_px: int = Field(ge=1)
    retry_long_edge_px: int = Field(ge=1)

    @model_validator(mode="after")
    def _retry_is_smaller(self) -> Self:
        if self.retry_long_edge_px >= self.reader_long_edge_px:
            raise ValueError("retry_long_edge_px must be smaller than reader_long_edge_px")
        return self


class PagesSettings(AutoScreenModel):
    max_pages_per_file: int = Field(ge=1)
    text_layer_min_words: int = Field(ge=1)


class IngestSettings(AutoScreenModel):
    skip_patterns: tuple[str, ...]
    slot_labels: tuple[str, ...]


class LinkingSettings(AutoScreenModel):
    name_match_min: float = Field(ge=0, le=100)


class ChecksSettings(AutoScreenModel):
    min_age: int = Field(ge=0)
    max_age: int = Field(ge=1)
    assume_gpa_scale_4: bool


class PathsSettings(AutoScreenModel):
    cache: str = Field(min_length=1)


class Settings(AutoScreenModel):
    ollama: OllamaSettings
    models: ModelSettings
    arabic_route: ArabicRouteSettings
    orientation: OrientationSettings
    image: ImageSettings
    pages: PagesSettings
    ingest: IngestSettings
    linking: LinkingSettings
    checks: ChecksSettings
    paths: PathsSettings


def load_settings(path: Path = DEFAULT_SETTINGS_PATH) -> Settings:
    """Read and validate a settings YAML file."""
    with path.open(encoding="utf-8") as fh:
        return Settings.model_validate(yaml.safe_load(fh))
