"""Orientation: Tesseract finds the angle, Python turns the page."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from autoscreen.ingest import orient
from autoscreen.ingest.orient import OrientationToolError, Osd, detect, parse_osd, turn_upright

ANSWER = """Page number: 0
Orientation in degrees: 270
Rotate: 90
Orientation confidence: 8.41
Script: Latin
Script confidence: 2.00
"""


def _reply(monkeypatch: pytest.MonkeyPatch, stdout: str, stderr: str = "", code: int = 0) -> list:
    seen: list[list[str]] = []

    def run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)

    monkeypatch.setattr(orient.subprocess, "run", run)
    return seen


def _marked() -> Image.Image:
    img = Image.new("RGB", (40, 20), "white")
    img.putpixel((0, 0), (255, 0, 0))
    return img


def test_parse_answer() -> None:
    assert parse_osd(ANSWER) == Osd(rotate=90, confidence=8.41)


@pytest.mark.parametrize("text", ["", "Rotate: 90", "Rotate: 45\nOrientation confidence: 9"])
def test_no_usable_answer(text: str) -> None:
    assert parse_osd(text) is None


def test_only_psm_0_is_ever_used(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _reply(monkeypatch, ANSWER)
    detect(Path("p.png"))
    assert seen == [["tesseract", "p.png", "-", "--psm", "0"]]
    src = Path(orient.__file__).parents[1]
    users = [p.name for p in src.rglob("*.py") if '"tesseract"' in p.read_text(encoding="utf-8")]
    assert users == ["orient.py"]  # no other module can start it
    assert not any("pytesseract" in p.read_text(encoding="utf-8") for p in src.rglob("*.py"))


def test_too_few_characters_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    _reply(monkeypatch, "", "Too few characters. Skipping this page", 1)
    assert detect(Path("p.png")) is None


def test_missing_osd_data_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    _reply(monkeypatch, "", "Error opening data file /x/osd.traineddata", 1)
    with pytest.raises(OrientationToolError, match="osd"):
        detect(Path("p.png"))


def test_missing_program_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(*_: Any, **__: Any) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(orient.subprocess, "run", run)
    with pytest.raises(OrientationToolError, match="not installed"):
        detect(Path("p.png"))


def test_timeout_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(cmd: list[str], **_: Any) -> None:
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(orient.subprocess, "run", run)
    assert detect(Path("p.png")) is None


@pytest.mark.parametrize("osd", [None, Osd(90, 0.99)])
def test_unsure_leaves_page_unchanged_and_flagged(osd: Osd | None) -> None:
    img = _marked()
    turned, angle, flags = turn_upright([img], osd, 1.0)
    assert turned[0].tobytes() == img.tobytes()
    assert (angle, flags) == (0, ("orientation_unsure",))


def test_turns_clockwise_at_exact_threshold() -> None:
    turned, angle, flags = turn_upright([_marked()], Osd(90, 1.0), 1.0)
    assert turned[0].size == (20, 40)
    assert turned[0].getpixel((19, 0)) == (255, 0, 0)  # top left goes to top right
    assert (angle, flags) == (90, ())
