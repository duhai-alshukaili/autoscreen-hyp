"""Turn pages upright. Tesseract detects the orientation only; it must never read text.

Spec: docs/specs/00-pages-and-images.md, step 0.5.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

TIMEOUT_SECONDS = 120
UNSURE = "orientation_unsure"

_ROTATE = re.compile(r"^Rotate:\s*(\d+)\s*$", re.MULTILINE)
_CONFIDENCE = re.compile(r"^Orientation confidence:\s*(-?\d+(?:\.\d+)?)\s*$", re.MULTILINE)


class OrientationToolError(RuntimeError):
    """Tesseract cannot run at all. This stops the run: every page would need it."""


@dataclass(frozen=True)
class Osd:
    rotate: int  # degrees clockwise that turn the page upright
    confidence: float


def parse_osd(text: str) -> Osd | None:
    rotate, confidence = _ROTATE.search(text), _CONFIDENCE.search(text)
    if rotate is None or confidence is None or int(rotate[1]) not in (0, 90, 180, 270):
        return None
    return Osd(int(rotate[1]), float(confidence[1]))


def detect(image: Path) -> Osd | None:
    """Ask Tesseract for the orientation. None when it gives no answer for this page."""
    try:
        done = subprocess.run(
            ["tesseract", str(image), "-", "--psm", "0"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError as error:
        raise OrientationToolError("the tesseract program is not installed") from error
    except subprocess.TimeoutExpired:
        return None
    if "traineddata" in done.stderr:
        raise OrientationToolError("Tesseract's osd data (osd.traineddata) is not installed")
    return parse_osd(done.stdout)


def turn_upright(
    images: Sequence[Image.Image], osd: Osd | None, min_confidence: float
) -> tuple[list[Image.Image], int, tuple[str, ...]]:
    """Turn every copy of one page. Returns the copies, the clockwise angle and any flags."""
    if osd is None or osd.confidence < min_confidence:
        return list(images), 0, (UNSURE,)
    if osd.rotate == 0:
        return list(images), 0, ()
    # Pillow turns counterclockwise.
    return [i.rotate(-osd.rotate, expand=True) for i in images], osd.rotate, ()
