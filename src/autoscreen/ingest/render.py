"""Render one page at a time to RGB, sized by pixels and never by DPI.

Spec: docs/specs/00-pages-and-images.md, steps 0.4 and 0.6. Colors are kept as they are.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, Self

import pymupdf
from PIL import Image, ImageOps

from autoscreen.settings import ImageSettings

LOW_RESOLUTION = "low_resolution"
SCAN_MIN_SHARE = 0.5  # a picture covering this much of a PDF page is the scan, not a logo

_mupdf: Any = pymupdf  # its functions carry no type hints
_mupdf.TOOLS.mupdf_display_errors(False)  # damaged files are reported as issues instead
_mupdf.TOOLS.mupdf_display_warnings(False)


class FileProblem(Exception):
    """The whole file cannot be used. ``flag`` goes on the SourceFile."""

    def __init__(self, flag: str) -> None:
        super().__init__(flag)
        self.flag = flag


class LostPage(ValueError):
    """The page's content is gone, though the PDF still lists the page."""


@dataclass(frozen=True)
class Rendered:
    """One page, not yet turned upright."""

    reader: Image.Image
    transcriber: Image.Image
    source_size: tuple[int, int]
    flags: tuple[str, ...] = ()
    text: str = ""
    words: int = 0


class PageSource(Protocol):
    page_count: int
    flags: tuple[str, ...]

    def render(self, number: int, cfg: ImageSettings) -> Rendered: ...
    def render_native(self, number: int, max_pixels: int) -> Image.Image | None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, *exc: object) -> None: ...


def _zooms(width: float, height: float, small: bool, cfg: ImageSettings) -> tuple[float, float]:
    """Scale factors for the readers' and the transcriber's copy."""
    reader = cfg.reader_long_edge_px / max(width, height)
    transcriber = (cfg.transcriber_pixels / (width * height)) ** 0.5
    # Only the readers' copy of a small picture is enlarged.
    return reader, min(transcriber, 1.0) if small else transcriber


def _capped(zoom: float, width: float, height: float, max_pixels: int) -> float:
    return min(zoom, (max_pixels / (width * height)) ** 0.5)


class PdfSource:
    def __init__(self, path: Path) -> None:
        try:
            self._doc = _mupdf.open(path, filetype="pdf")
        except (RuntimeError, ValueError) as error:
            raise FileProblem("unreadable") from error
        if self._doc.needs_pass:
            self._doc.close()
            raise FileProblem("encrypted")
        self.page_count: int = self._doc.page_count
        if self.page_count == 0:
            self._doc.close()
            raise FileProblem("unreadable")
        self.flags: tuple[str, ...] = ("pdf_repaired",) if self._doc.is_repaired else ()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self._doc.close()

    def render(self, number: int, cfg: ImageSettings) -> Rendered:
        page = self._doc.load_page(number - 1)
        width, height = page.rect.width, page.rect.height
        words = len(page.get_text("words"))
        # The size in points says nothing about a scan's quality; its embedded picture does.
        pictures = [max(i["width"], i["height"]) for i in page.get_image_info()]
        small = words == 0 and bool(pictures) and max(pictures) < cfg.small_source_px
        # Vector drawing at any size is sharp, so both copies are drawn from the PDF itself.
        reader, transcriber = _zooms(width, height, False, cfg)
        reader_copy = self._draw(page, reader)
        if self._doc.is_repaired and reader_copy.getcolors(1) is not None:
            # MuPDF replaces a lost page with an empty one. That is not "nothing printed".
            raise LostPage("empty page in a damaged PDF")
        return Rendered(
            reader=reader_copy,
            transcriber=self._draw(page, transcriber),
            source_size=(round(width), round(height)),
            flags=(LOW_RESOLUTION,) if small else (),
            text=page.get_text(),
            words=words,
        )

    def render_native(self, number: int, max_pixels: int) -> Image.Image | None:
        """The page at the size of its scan. None for a page that is not one scanned picture."""
        page = self._doc.load_page(number - 1)
        width, height = page.rect.width, page.rect.height
        for info in page.get_image_info():
            x0, y0, x1, y1 = info["bbox"]
            if (x1 - x0) * (y1 - y0) >= SCAN_MIN_SHARE * width * height:
                zoom = max(info["width"], info["height"]) / max(x1 - x0, y1 - y0)
                return self._draw(page, _capped(zoom, width, height, max_pixels))
        return None

    @staticmethod
    def _draw(page: Any, zoom: float) -> Image.Image:
        pix = page.get_pixmap(
            matrix=_mupdf.Matrix(zoom, zoom), colorspace=_mupdf.csRGB, alpha=False
        )
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        # MuPDF rounds outwards, which can add one pixel.
        want = (round(page.rect.width * zoom), round(page.rect.height * zoom))
        return img if img.size == want else img.crop((0, 0, *want))


class PictureSource:
    page_count = 1
    flags: tuple[str, ...] = ()

    def __init__(self, path: Path) -> None:
        try:
            with Image.open(path) as raw:
                raw.load()
                self._img = _to_rgb(ImageOps.exif_transpose(raw))
        # Pillow raises SyntaxError and ValueError for some broken files.
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
            raise FileProblem("unreadable") from error

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self._img.close()

    def render(self, number: int, cfg: ImageSettings) -> Rendered:
        width, height = self._img.size
        small = max(width, height) < cfg.small_source_px
        reader, transcriber = _zooms(width, height, small, cfg)
        return Rendered(
            reader=self._scale(reader),
            transcriber=self._scale(transcriber),
            source_size=(width, height),
            flags=(LOW_RESOLUTION,) if small else (),
        )

    def render_native(self, number: int, max_pixels: int) -> Image.Image | None:
        return self._scale(_capped(1.0, *self._img.size, max_pixels))

    def _scale(self, zoom: float) -> Image.Image:
        width, height = self._img.size
        size = (max(1, round(width * zoom)), max(1, round(height * zoom)))
        if size == self._img.size:
            return self._img.copy()
        return self._img.resize(size, Image.Resampling.LANCZOS)


def _to_rgb(img: Image.Image) -> Image.Image:
    if img.mode.startswith("I"):  # 16-bit gray: a plain convert would clip it to white
        return img.convert("I").point(lambda v: v * (1 / 257)).convert("L").convert("RGB")
    if "A" in img.getbands() or "transparency" in img.info:
        img = img.convert("RGBA")
        white = Image.new("RGBA", img.size, "white")
        return Image.alpha_composite(white, img).convert("RGB")
    return img.convert("RGB")


def open_source(path: Path, real_format: str | None) -> PageSource:
    if real_format == "pdf":
        return PdfSource(path)
    if real_format in ("jpeg", "png"):
        return PictureSource(path)
    raise FileProblem("unsupported_format")
