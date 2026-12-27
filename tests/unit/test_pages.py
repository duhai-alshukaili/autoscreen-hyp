"""Rendering, turning and caching of page images."""

import io
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageChops, ImageStat

from autoscreen.ingest import pages as pages_mod
from autoscreen.ingest.files import make_source_file
from autoscreen.ingest.orient import Osd
from autoscreen.ingest.pages import FileRender, native_copy, render_file
from autoscreen.models import PageImage
from autoscreen.settings import Settings
from tests.conftest import APPLICANTS

TEXT = "The quick brown fox jumps over the lazy dog and signs the certificate. " * 25


@pytest.fixture
def no_osd(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip real orientation detection where a test is about something else."""
    monkeypatch.setattr(pages_mod, "detect", lambda _: Osd(0, 9.0))


def _render(path: Path, settings: Settings, cache: Path) -> FileRender:
    sf = make_source_file(path, path.parent, "X", settings.ingest.slot_labels)
    return render_file(sf, path, settings, cache)


def _open(cache: Path, page: PageImage, copy: str = "reader") -> Image.Image:
    return Image.open(cache / getattr(page.png_paths, copy))


def _pdf(path: Path, n: int = 1, size: tuple[int, int] = (595, 842), text: str = TEXT) -> Path:
    with pymupdf.open() as doc:
        for _ in range(n):
            page = doc.new_page(width=size[0], height=size[1])
            page.insert_textbox(page.rect + (50, 50, -50, -50), text, fontsize=size[0] / 45)
        doc.save(path)
    return path


def _picture(size: tuple[int, int]) -> Image.Image:
    img = Image.new("RGB", size, "white")
    img.paste((200, 0, 0), (0, 0, size[0] // 4, size[1] // 4))  # red top-left corner
    return img


def _difference(a: Image.Image, b: Image.Image) -> float:
    return ImageStat.Stat(ImageChops.difference(a.convert("L"), b.convert("L"))).mean[0]


@pytest.mark.usefixtures("no_osd")
@pytest.mark.parametrize("size", [(2229, 3313), (595, 842), (3313, 2229)])
def test_pdf_pages_are_sized_by_pixels(
    size: tuple[int, int], settings: Settings, tmp_path: Path
) -> None:
    (page,) = _render(_pdf(tmp_path / "a.pdf", size=size), settings, tmp_path / "c").pages
    reader, ocr = _open(tmp_path / "c", page), _open(tmp_path / "c", page, "transcriber")
    assert max(reader.size) == settings.image.reader_long_edge_px
    assert reader.size == page.image_size
    assert reader.mode == ocr.mode == "RGB"
    assert ocr.width * ocr.height == pytest.approx(settings.image.transcriber_pixels, rel=0.002)
    assert page.source_size == size
    assert page.flags == ()


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_turned_page_comes_back_upright(angle: int, settings: Settings, tmp_path: Path) -> None:
    (page,) = _render(_pdf(tmp_path / "a.pdf"), settings, tmp_path / "c").pages
    upright = _open(tmp_path / "c", page)
    upright.rotate(angle, expand=True).save(tmp_path / "b.png")
    (page,) = _render(tmp_path / "b.png", settings, tmp_path / "c").pages
    assert page.rotation == angle  # rotated counterclockwise, so turned back clockwise
    back = _open(tmp_path / "c", page)
    assert back.size == upright.size
    assert _difference(back, upright) < 1
    if angle == 180:  # the comparison would notice an upside-down page
        assert _difference(back.rotate(180), upright) > 5
    ocr = _open(tmp_path / "c", page, "transcriber")
    assert _difference(ocr.resize(upright.size), upright) < 5


@pytest.mark.parametrize("osd", [None, Osd(180, 0.4)])
def test_unsure_orientation(
    osd: Osd | None, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pages_mod, "detect", lambda _: osd)
    _picture((2000, 1000)).save(tmp_path / "a.png")
    (page,) = _render(tmp_path / "a.png", settings, tmp_path / "c").pages
    assert page.flags == ("orientation_unsure",)
    assert page.rotation == 0
    assert page.orientation_confidence == (osd.confidence if osd else None)
    assert _difference(_open(tmp_path / "c", page), _picture((2000, 1000))) == 0


@pytest.mark.usefixtures("no_osd")
def test_small_picture_is_upscaled_for_readers_only(settings: Settings, tmp_path: Path) -> None:
    _picture((344, 226)).save(tmp_path / "id.png")
    (page,) = _render(tmp_path / "id.png", settings, tmp_path / "c").pages
    assert page.flags == ("low_resolution",)
    assert page.source_size == (344, 226)
    assert _open(tmp_path / "c", page).size == (2000, 1314)
    assert _open(tmp_path / "c", page, "transcriber").size == (344, 226)


@pytest.mark.usefixtures("no_osd")
@pytest.mark.parametrize(("width", "flags"), [(699, ("low_resolution",)), (700, ())])
def test_small_source_boundary(
    width: int, flags: tuple[str, ...], settings: Settings, tmp_path: Path
) -> None:
    _picture((width, 400)).save(tmp_path / "id.png")
    assert _render(tmp_path / "id.png", settings, tmp_path / "c").pages[0].flags == flags


@pytest.mark.usefixtures("no_osd")
@pytest.mark.parametrize(("width", "flags"), [(400, ("low_resolution",)), (1600, ())])
def test_pdf_resolution_is_that_of_its_scan(
    width: int, flags: tuple[str, ...], settings: Settings, tmp_path: Path
) -> None:
    buf = io.BytesIO()
    _picture((width, width // 2)).save(buf, "PNG")
    with pymupdf.open() as doc:
        doc.new_page(width=300, height=150).insert_image((0, 0, 300, 150), stream=buf.getvalue())
        doc.save(tmp_path / "scan.pdf")
    assert _render(tmp_path / "scan.pdf", settings, tmp_path / "c").pages[0].flags == flags


@pytest.mark.usefixtures("no_osd")
def test_exif_orientation_and_mixed_case_extension(settings: Settings, tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[274] = 6  # stored sideways: turn 90 degrees clockwise to view
    _picture((1000, 800)).rotate(90, expand=True).save(tmp_path / "p.JpG", "JPEG", exif=exif)
    (page,) = _render(tmp_path / "p.JpG", settings, tmp_path / "c").pages
    assert page.source_size == (1000, 800)
    r, g, _ = _open(tmp_path / "c", page).getpixel((50, 50))  # type: ignore[misc]
    assert r > 150 and g < 60


@pytest.mark.usefixtures("no_osd")
def test_transparent_and_16_bit_pictures_are_not_blank(settings: Settings, tmp_path: Path) -> None:
    clear = Image.new("RGBA", (800, 800), (0, 0, 0, 0))
    clear.save(tmp_path / "clear.png")
    (page,) = _render(tmp_path / "clear.png", settings, tmp_path / "c").pages
    assert _open(tmp_path / "c", page).getpixel((5, 5)) == (255, 255, 255)
    Image.new("I;16", (800, 800), 128 * 257).save(tmp_path / "deep.png")
    (page,) = _render(tmp_path / "deep.png", settings, tmp_path / "c").pages
    assert _open(tmp_path / "c", page).getpixel((5, 5)) == (128, 128, 128)


@pytest.mark.usefixtures("no_osd")
def test_text_layer_needs_enough_words(settings: Settings, tmp_path: Path) -> None:
    n = settings.pages.text_layer_min_words
    for words, kept in ((n, True), (n - 1, False)):
        path = _pdf(tmp_path / f"{words}.pdf", text="word " * words)
        text = _render(path, settings, tmp_path / "c").pages[0].text_layer
        assert text.split() == (["word"] * words if kept else [])


@pytest.mark.usefixtures("no_osd")
def test_truncation_is_reported(settings: Settings, tmp_path: Path) -> None:
    limit = settings.pages.max_pages_per_file
    done = _render(_pdf(tmp_path / "a.pdf", n=limit + 1), settings, tmp_path / "c")
    assert [p.page for p in done.pages] == list(range(1, limit + 1))
    assert (done.flags, done.page_count) == (("truncated",), limit + 1)
    assert _render(_pdf(tmp_path / "b.pdf", n=limit), settings, tmp_path / "c").flags == ()


@pytest.mark.parametrize(
    ("name", "content", "flag"),
    [
        ("a.pdf", b"%PDF-1.7\nnot really", "unreadable"),
        ("a.jpg", b"\xff\xd8\xff\xe0broken", "unreadable"),
        ("a.docx", b"PK\x03\x04rest", "unsupported_format"),
        ("a.pdf", b"", "unsupported_format"),
    ],
)
def test_bad_files_are_flagged(
    name: str, content: bytes, flag: str, settings: Settings, tmp_path: Path
) -> None:
    (tmp_path / name).write_bytes(content)
    done = _render(tmp_path / name, settings, tmp_path / "c")
    assert (done.pages, done.flags) == ((), (flag,))


@pytest.mark.usefixtures("no_osd")
def test_empty_page_counts_as_lost_only_in_a_damaged_pdf(
    settings: Settings, tmp_path: Path
) -> None:
    blank = _pdf(tmp_path / "blank.pdf", text="")
    assert len(_render(blank, settings, tmp_path / "c").pages) == 1
    data = blank.read_bytes()
    (tmp_path / "cut.pdf").write_bytes(data[: data.rindex(b"xref") - 5])  # no page table
    done = _render(tmp_path / "cut.pdf", settings, tmp_path / "c")
    assert (done.pages, done.flags) == ((), ("unreadable",))


def test_cut_short_picture_is_unreadable(settings: Settings, tmp_path: Path) -> None:
    buf = io.BytesIO()
    Image.effect_noise((900, 900), 50).save(buf, "JPEG")
    (tmp_path / "a.jpg").write_bytes(buf.getvalue()[: len(buf.getvalue()) // 2])
    assert _render(tmp_path / "a.jpg", settings, tmp_path / "c").flags == ("unreadable",)


def test_encrypted_pdf(settings: Settings, tmp_path: Path) -> None:
    with pymupdf.open(_pdf(tmp_path / "plain.pdf")) as doc:
        doc.save(tmp_path / "a.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x")
    assert _render(tmp_path / "a.pdf", settings, tmp_path / "c").flags == ("encrypted",)


@pytest.mark.usefixtures("no_osd")
def test_one_bad_page_does_not_lose_the_others(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = pages_mod.PdfSource.render

    def render(self: pages_mod.PdfSource, number: int, cfg: object) -> object:
        if number == 2:
            raise RuntimeError("bad page")
        return real(self, number, cfg)  # type: ignore[arg-type]

    monkeypatch.setattr(pages_mod.PdfSource, "render", render)
    for _ in range(2):  # the same from the cache
        done = _render(_pdf(tmp_path / "a.pdf", n=3), settings, tmp_path / "c")
        assert [p.page for p in done.pages] == [1, 3]
        assert (done.flags, done.failed_pages) == (("page_error",), (2,))


def test_second_run_uses_the_cache(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _pdf(tmp_path / "a.pdf", n=2)
    first = _render(path, settings, tmp_path / "c")
    assert (first.cache_hits, first.cache_misses) == (0, 2)
    monkeypatch.setattr(pages_mod, "open_source", lambda *_: pytest.fail("rendered again"))
    again = _render(path, settings, tmp_path / "c")
    assert (again.cache_hits, again.cache_misses) == (2, 0)
    assert again.pages == first.pages


def test_changed_settings_render_again(settings: Settings, tmp_path: Path) -> None:
    path = _pdf(tmp_path / "a.pdf")
    _render(path, settings, tmp_path / "c")
    image = settings.image.model_copy(update={"reader_long_edge_px": 1500})
    changed = settings.model_copy(update={"image": image})
    done = _render(path, changed, tmp_path / "c")
    assert done.cache_misses == 1
    assert max(done.pages[0].image_size) == 1500


def test_the_sideways_certificate_comes_out_upright(settings: Settings, page_cache: Path) -> None:
    folder = next((APPLICANTS / "LECTURER_PREP").glob("Aisha*"))
    images = {}
    for name in ("*شهادة_البكالوريوس.png", "*شهادة_مسح_ضوئي.png"):
        (page,) = _render(next(folder.glob(name)), settings, page_cache).pages
        images[name] = (page, _open(page_cache, page))
    (upright, a), (sideways, b) = images.values()
    assert upright.rotation == 0
    assert sideways.rotation in (90, 270)
    assert "orientation_unsure" not in sideways.flags
    # Different scans of one certificate: closer to the upright one than to it upside down.
    small = (300, 300)
    a, b = a.resize(small), b.resize(small)
    assert _difference(a, b) < _difference(a, b.rotate(180))


@pytest.mark.usefixtures("no_osd")
@pytest.mark.parametrize("angle", [0, 90])
def test_native_copy_has_the_scans_own_size_and_is_upright(
    angle: int, settings: Settings, tmp_path: Path
) -> None:
    path = tmp_path / "scan.png"
    Image.new("RGB", (800, 1000), "white").save(path)
    sf = make_source_file(path, tmp_path, "x", ())
    (page,) = render_file(sf, path, settings, tmp_path / "cache").pages
    page = page.model_copy(update={"rotation": angle})
    data = native_copy(sf, path, page, settings, tmp_path / "cache")
    assert data is not None
    assert Image.open(io.BytesIO(data)).size == ((800, 1000) if angle == 0 else (1000, 800))


@pytest.mark.usefixtures("no_osd")
def test_native_copy_is_limited_or_absent(settings: Settings, tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    big, small, drawn, scan = (tmp_path / n for n in ("big.png", "small.png", "d.pdf", "s.pdf"))
    Image.new("RGB", (3000, 4000), "white").save(big)
    Image.new("RGB", (300, 200), "white").save(small)
    _pdf(drawn)
    with pymupdf.open() as doc:
        doc.new_page(width=600, height=900).insert_image((0, 0, 600, 900), filename=str(small))
        doc.new_page(width=600, height=900).insert_image((0, 0, 90, 60), filename=str(small))
        doc.save(scan)

    def native(path: Path, n: int = 0) -> tuple[int, int] | None:
        sf = make_source_file(path, tmp_path, "x", ())
        page = render_file(sf, path, settings, cache).pages[n]
        data = native_copy(sf, path, page, settings, cache)
        return Image.open(io.BytesIO(data)).size if data else None

    size = native(big)
    assert size is not None
    limit = settings.image.transcriber_retry_max_pixels
    assert 0.99 * limit < size[0] * size[1] <= 1.01 * limit
    assert native(small) is None  # the transcriber's copy already has its own size
    assert native(drawn) is None  # drawn text has no pixel size of its own
    assert native(scan, 1) is None  # a logo is not a scan
