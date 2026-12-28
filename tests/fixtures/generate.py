"""Generate the synthetic applicant fixtures.

Usage:  uv run python tests/fixtures/generate.py [OUT_DIR]

Writes, under OUT_DIR (default: this folder):
  applicants/<ROUTE>/<Applicant Name>/<files>   fake uploads, named like the portal names them
  applicants.xlsx                               fake applicant register
  labels.yaml                                   ground truth: expected types, flags and facts,
                                                and per page the values exactly as printed

In labels.yaml, each page has:
  values        what a perfect reader returns. A field that is not listed is not printed.
  also_printed  other correct forms on the page (Hijri date, the Arabic of a bilingual page)
  traps         field -> printed values that are the wrong answer for that field, such as a
                student number for civil_id_number or a semester GPA for gpa

Every name, number and institution here is invented. Every page carries a SPECIMEN footer.
Output is deterministic: PDFs have fixed metadata and no random ID, upload UUIDs are uuid5 of
a fixed namespace, and scan noise comes from a seeded generator. (The xlsx embeds zip
timestamps, so compare it by cell values, not bytes.)

Arabic text needs the Noto Sans Arabic font; set AUTOSCREEN_FIXTURE_FONT_DIR if it is not in
/usr/share/fonts/truetype/noto.
"""

from __future__ import annotations

import html as html_lib
import io
import math
import os
import random
import re
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
import pymupdf
import yaml
from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
FONT_DIR = Path(os.environ.get("AUTOSCREEN_FIXTURE_FONT_DIR", "/usr/share/fonts/truetype/noto"))
ARABIC_FONT = "NotoSansArabic-Regular.ttf"
UUID_NAMESPACE = uuid.UUID("6f1c3a52-0000-4000-8000-a5c12ee70000")  # fixed, invented
FIXED_PDF_DATE = "D:20250901000000Z"
A4 = (595.0, 842.0)
ID_CARD = (243.0, 153.0)  # 85.6 x 54 mm
FOOTER = "SPECIMEN \u2013 SYNTHETIC TEST DOCUMENT \u2013 NOT A REAL RECORD"

CSS = f"""
@font-face {{ font-family: ar; src: url({ARABIC_FONT}); }}
body {{ font-family: sans-serif; font-size: 11pt; }}
h1 {{ font-size: 17pt; text-align: center; margin: 4pt 0; }}
h2 {{ font-size: 13pt; text-align: center; margin: 4pt 0; }}
p {{ margin: 4pt 0; }}
.c {{ text-align: center; }}
.ar {{ font-family: ar; text-align: right; }}  /* no direction:rtl: it flips alignment */
.arc {{ font-family: ar; text-align: center; }}
.small {{ font-size: 8pt; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border: 0.5pt solid #444; padding: 1pt 3pt; font-size: 9pt; }}
.foot {{ font-size: 7pt; color: #555; text-align: center; }}
.cardfoot {{ font-size: 4.5pt; color: #555; text-align: center; }}
.card p {{ font-size: 6pt; margin: 0.5pt 0; }}
.card .ar {{ font-size: 6.5pt; }}
.card .mrz {{ font-family: monospace; font-size: 11pt; margin: 0; }}
"""

# ---------------------------------------------------------------------------
# Rendering primitives
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Page:
    html: str
    size: tuple[float, float] = A4
    page_type: str = "UNKNOWN"
    values: dict[str, Any] = field(default_factory=dict)
    also_printed: dict[str, list[str]] = field(default_factory=dict)
    traps: dict[str, list[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Every labelled value must really be printed on the page."""
        text = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", self.html)).split())
        extra = [v for d in (self.also_printed, self.traps) for vs in d.values() for v in vs]
        for value in [*_leaves(self.values), *extra]:
            if value not in text:
                raise ValueError(f"labelled value is not printed on the page: {value!r}")


def _leaves(node: Any, key: str = "") -> list[str]:
    if isinstance(node, dict):
        return [v for k, child in node.items() for v in _leaves(child, k)]
    if isinstance(node, list):
        return [v for child in node for v in _leaves(child, key)]
    if key == "degree_level":  # a category, not a printed value
        return []
    if key == "holder_name_en":  # may be split over two boxes
        return str(node).split()
    return [str(node)]


def _archive() -> pymupdf.Archive:
    if not (FONT_DIR / ARABIC_FONT).exists():
        raise FileNotFoundError(f"{ARABIC_FONT} not found in {FONT_DIR}")
    return pymupdf.Archive(str(FONT_DIR))


def build_pdf(pages: list[Page]) -> pymupdf.Document:
    """Lay out HTML pages with Story + DocumentWriter.

    (Page.insert_htmlbox is not used: it names its form XObjects from the clock and a random
    number, which makes the bytes differ on every run.)
    """
    arch = _archive()
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    for pg in pages:
        w, h = pg.size
        margin = 36.0 if w > 300 else 10.0
        foot_h = 14.0 if w > 300 else 9.0
        dev = writer.begin_page(pymupdf.Rect(0, 0, w, h))
        boxes = [
            (pg.html, pymupdf.Rect(margin, margin, w - margin, h - margin - foot_h)),
            (
                f'<p class="{"foot" if w > 300 else "cardfoot"}">{FOOTER}</p>',
                pymupdf.Rect(margin, h - margin - foot_h, w - margin, h - margin / 4),
            ),
        ]
        for html, rect in boxes:
            story = pymupdf.Story(html, user_css=CSS, archive=arch)
            more, _ = story.place(rect)
            if more:
                raise ValueError(f"fixture content overflows its page: {html[:60]!r}")
            story.draw(dev)
        writer.end_page()
    writer.close()
    return pymupdf.open("pdf", buf.getvalue())


def pdf_bytes(doc: pymupdf.Document) -> bytes:
    doc.set_metadata(
        {
            "title": "",
            "author": "",
            "subject": "",
            "keywords": "",
            "creator": "autoscreen-fixtures",
            "producer": "autoscreen-fixtures",
            "creationDate": FIXED_PDF_DATE,
            "modDate": FIXED_PDF_DATE,
        }
    )
    data: bytes = doc.tobytes(garbage=4, deflate=True, no_new_id=True)
    return data


def text_pdf(pages: list[Page]) -> bytes:
    """PDF with a real text layer."""
    return pdf_bytes(build_pdf(pages))


def rasterize(pages: list[Page], dpi: int) -> list[Image.Image]:
    doc = build_pdf(pages)
    out = []
    for page in doc:
        pix = page.get_pixmap(dpi=dpi)
        out.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    return out


def scan_effect(img: Image.Image, seed: int, angle: float, color: bool = False) -> Image.Image:
    """Slight tilt, blur and seeded specks: looks like a flatbed scan. Grayscale by default."""
    rng = random.Random(seed)
    white: Any = (255, 255, 255) if color else 255
    g = img.convert("RGB" if color else "L").rotate(
        angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=white
    )
    draw = ImageDraw.Draw(g)
    w, h = g.size
    for _ in range(w * h // 4000):
        x, y = rng.randrange(w), rng.randrange(h)
        shade = rng.randrange(60, 200)
        draw.point((x, y), fill=(shade,) * 3 if color else shade)
    return g.filter(ImageFilter.GaussianBlur(0.6))


def security_pattern(img: Image.Image) -> Image.Image:
    """Print the page over colored wavy lines, like the background of a certificate."""
    w, h = img.size
    tint = Image.new("RGB", (w, h), (238, 246, 236))
    draw = ImageDraw.Draw(tint)
    for color, step, amp, period, phase in (
        ((150, 200, 160), 14, 18, 210, 0.0),
        ((225, 170, 175), 18, 26, 330, 1.3),
        ((160, 185, 225), 22, 34, 270, 2.1),
    ):
        for y0 in range(-amp, h + amp, step):
            line = [
                (x, y0 + round(amp * math.sin(2 * math.pi * x / period + phase)))
                for x in range(0, w + 6, 6)
            ]
            draw.line(line, fill=color, width=2)
    return ImageChops.multiply(img.convert("RGB"), tint)


def jpeg_bytes(img: Image.Image, quality: int = 75, orientation: int | None = None) -> bytes:
    buf = io.BytesIO()
    if orientation is None:
        img.save(buf, format="JPEG", quality=quality)
    else:
        exif = Image.Exif()
        exif[0x0112] = orientation
        img.save(buf, format="JPEG", quality=quality, exif=exif.tobytes())
    return buf.getvalue()


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def _images_to_pdf(images: list[Image.Image], dpi: int) -> bytes:
    doc = pymupdf.open()
    for img in images:
        # Page.insert_image names the image XObject from the clock and a random number; MuPDF's
        # own image-to-PDF conversion uses stable names. JPEG DPI metadata sets the page size.
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=70, dpi=(dpi, dpi))
        with pymupdf.open("jpeg", buf.getvalue()) as img_doc:
            page_pdf = pymupdf.open("pdf", img_doc.convert_to_pdf())
        doc.insert_pdf(page_pdf)
    return pdf_bytes(doc)


def scanned_pdf(pages: list[Page], seed: int, dpi: int = 150, pattern: bool = False) -> bytes:
    """Image-only PDF (no text layer), one scanned image per page."""
    scans = []
    for i, img in enumerate(rasterize(pages, dpi)):
        angle = [0.8, -0.6, 1.2, -1.0][(seed + i) % 4]
        if pattern:
            img = security_pattern(img)
        scans.append(scan_effect(img, seed * 100 + i, angle, color=pattern))
    return _images_to_pdf(scans, dpi)


def oversized_pdf(page: Page, seed: int, size: tuple[int, int] = (2229, 3313)) -> bytes:
    """A scan stored at one pixel per point, so the PDF declares a huge page."""
    w, h = size
    img = rasterize([page], round(72 * w / page.size[0]))[0]
    sheet = Image.new("RGB", size, (255, 255, 255))
    sheet.paste(img.crop((0, 0, min(w, img.width), min(h, img.height))), (0, 0))
    return _images_to_pdf([scan_effect(sheet, seed, 0.6).resize(size)], 72)


def scanned_image(page: Page, seed: int, dpi: int = 200) -> Image.Image:
    return scan_effect(rasterize([page], dpi)[0], seed, 0.5)


def small_image(page: Page, seed: int, width: int) -> Image.Image:
    """A picture saved far too small, as some ID cards are."""
    img = scanned_image(page, seed, dpi=300)
    size = (width, round(img.height * width / img.width))
    return img.resize(size, Image.Resampling.LANCZOS)


def phone_photo(page: Page, seed: int, dpi: int = 120) -> Image.Image:
    """Document lying on a desk, photographed at a small angle (display orientation)."""
    img = rasterize([page], dpi)[0]
    pad = img.width // 8
    canvas = Image.new("RGB", (img.width + 2 * pad, img.height + 2 * pad), (92, 84, 76))
    canvas.paste(img, (pad, pad))
    canvas = canvas.rotate(2.5, resample=Image.Resampling.BICUBIC, fillcolor=(92, 84, 76))
    rng = random.Random(seed)
    draw = ImageDraw.Draw(canvas)
    for _ in range(canvas.width * canvas.height // 6000):
        x, y = rng.randrange(canvas.width), rng.randrange(canvas.height)
        draw.point((x, y), fill=(rng.randrange(40, 120),) * 3)
    return canvas.filter(ImageFilter.GaussianBlur(0.8))


def portrait_photo() -> Image.Image:
    """Passport-style photo: shapes only, almost no text."""
    img = Image.new("RGB", (413, 531), (205, 220, 235))
    d = ImageDraw.Draw(img)
    d.ellipse((126, 90, 286, 270), fill=(180, 140, 110))
    d.pieslice((56, 300, 356, 640), 180, 360, fill=(40, 50, 70))
    d.text((8, 516), "SPECIMEN", fill=(120, 120, 120))
    return img


# ---------------------------------------------------------------------------
# Invented people and documents
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Degree:
    level: str  # BACHELOR | MASTER | PHD
    title: str  # e.g. "Bachelor of Science"
    major: str
    institution: str
    country: str  # ISO alpha-2
    country_name: str
    award_date: str  # ISO
    award_date_text: str
    gpa: str | None  # as printed, e.g. "3.42 / 4.00" or "82%"
    classification: str | None = None
    code_prefix: str = "GEN"


@dataclass
class Person:
    app_no: str
    route: str
    folder: str
    register_name: str
    name_ar: str
    civil_id: str
    dob: str  # ISO
    dob_text: str  # as printed dd/mm/yyyy
    sex: str
    job_type: str
    job_code: str
    specialization: str
    english_claim: str | None
    register_id: str | None = None  # defaults to civil_id
    degrees: list[Degree] = field(default_factory=list)

    @property
    def student_no(self) -> str:
        """Eight digits, like a civil number, so a reader can mistake it for one."""
        return f"2019{self.app_no[-4:]}"


NORTHBAY = "Northbay College of Applied Sciences"
WEXMOOR = "Wexmoor University"
KINABALU = "Kinabalu Metropolitan University"
COOLABAH = "Coolabah University"
MAPLECREST = "Maplecrest University"
EMPLOYER = "University of Technology and Applied Sciences"
BRANCH = "Rustaq"
ID_EXPIRY = "14/02/2029"

COURSES = [
    "Foundations of {m}",
    "Academic Writing",
    "Calculus I",
    "Introduction to Statistics",
    "Principles of {m}",
    "Research Methods",
    "{m} Laboratory I",
    "Professional Ethics",
    "Advanced {m} I",
    "Data Analysis",
    "{m} Seminar",
    "Applied {m}",
    "Advanced {m} II",
    "Technical Communication",
    "{m} Project I",
    "Elective in {m}",
    "{m} Project II",
    "Internship",
]
GRADES = ["A", "B+", "A-", "B", "A", "B+", "A-", "C+", "B", "A"]


# Semester results around the cumulative one. The offsets add up to zero.
GPA_OFFSETS = (-0.21, 0.08, -0.05, 0.12, -0.09, 0.15)
PERCENT_OFFSETS = (-4, 2, -1, 2, -2, 3)


def _prune(values: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in values.items() if v is not None}


def _gpa_parts(gpa: str | None) -> tuple[str | None, str | None]:
    """'3.42 / 4.00' -> ('3.42', '4.00'); '82%' -> ('82%', None)."""
    if gpa is None or " / " not in gpa:
        return gpa, None
    value, scale = gpa.split(" / ")
    return value, scale


def degree_values(d: Degree, **kw: str | None) -> dict[str, Any]:
    """Label for one degree entry. Fields a page does not print are passed as None."""
    gpa, scale = _gpa_parts(d.gpa)
    values: dict[str, Any] = {
        "degree_level": d.level,
        "degree_title": d.title,
        "major": d.major,
        "institution": d.institution,
        "institution_country": d.country_name,
        "award_date": d.award_date_text,
        "gpa": gpa,
        "gpa_scale": scale,
        "classification": d.classification,
    }
    return _prune(values | kw)


def id_card(p: Person) -> Page:
    name_en = p.register_name.upper()
    html = f"""<div class="card">
<p class="c"><b>SULTANATE OF OMAN</b> &nbsp; <span class="ar">سلطنة عمان</span></p>
<p class="c">ROYAL OMAN POLICE &ndash; DIRECTORATE GENERAL OF CIVIL STATUS</p>
<p class="c"><b>IDENTITY CARD</b> &nbsp; <span class="ar">البطاقة الشخصية</span></p>
<p class="ar">الاسم: {p.name_ar}</p>
<p>Name: {name_en}</p>
<p>Civil Number: {p.civil_id}</p>
<p>Date of Birth: {p.dob_text} &nbsp; Sex: {p.sex}</p>
<p>Nationality: OMANI &nbsp; Expiry Date: {ID_EXPIRY}</p>
</div>"""
    values = {
        "holder_name_en": name_en,
        "holder_name_ar": p.name_ar,
        "civil_id_number": p.civil_id,
        "date_of_birth": p.dob_text,
        "nationality": "OMANI",
    }
    return Page(html, ID_CARD, "NATIONAL_ID", values, traps={"date_of_birth": [ID_EXPIRY]})


def mrz_check_digit(text: str) -> str:
    """ICAO Doc 9303 part 3, section 4.9: weights 7, 3, 1; A-Z are 10 to 35; '<' is 0."""
    values = [0 if c == "<" else int(c, 36) for c in text]
    return str(sum(v * (7, 3, 1)[i % 3] for i, v in enumerate(values)) % 10)


def mrz_lines(p: Person) -> list[str]:
    """Three-line zone of a card-sized document (TD1, ICAO Doc 9303 part 5)."""

    def yymmdd(text: str) -> str:
        day, month, year = text.split("/")
        return year[2:] + month + day

    number = p.civil_id.ljust(9, "<")
    one = f"IDOMN{number}{mrz_check_digit(number)}".ljust(30, "<")
    dob, expiry = yymmdd(p.dob_text), yymmdd(ID_EXPIRY)
    born = dob + mrz_check_digit(dob)
    until = expiry + mrz_check_digit(expiry)
    optional = "<" * 11
    total = mrz_check_digit(one[5:] + born + until + optional)
    given, family = p.register_name.upper().split(" AL ")
    name = f"AL<{family}<<{given}".replace(" ", "<").ljust(30, "<")
    assert len(name) == 30
    return [one, f"{born}{p.sex}{until}OMN{optional}{total}", name]


def id_card_back(p: Person) -> Page:
    """Invented layout; only the machine-readable zone follows a standard."""
    lines = mrz_lines(p)
    zone = "".join(f'<p class="mrz">{html_lib.escape(line)}</p>' for line in lines)
    html = f"""<div class="card">
<p>This card is the property of the issuing authority. If found, hand it in at any police station.</p>
<p class="ar">هذه البطاقة ملك للجهة المصدرة لها</p>
<p>Issuing office: XX901</p>
<br/><br/>
{zone}
</div>"""
    return Page(html, ID_CARD, "NATIONAL_ID", {"mrz_lines": lines})


def cv_page(p: Person, employed: bool) -> Page:
    edu = "".join(
        f"<li>{d.title} in {d.major}, {d.institution}, {d.country_name} ({d.award_date[:4]})"
        f"{', GPA ' + d.gpa if d.gpa else ''}</li>"
        for d in p.degrees
    )
    exp = (
        f"<li>Laboratory Technician, {EMPLOYER}, {BRANCH} (2019 &ndash; present). Supports teaching "
        "laboratories, prepares course materials and maintains equipment.</li>"
        if employed
        else "<li>Teaching Assistant (volunteer), community learning centre, 2023 &ndash; 2024.</li>"
    )
    html = f"""
<h1>Curriculum Vitae</h1>
<p class="c"><b>{p.register_name}</b></p>
<p class="c small">Email: applicant{p.app_no}@example.invalid &nbsp; Phone: +968 9000 {p.app_no[-4:]}</p>
<h2>Personal Information</h2>
<p>Nationality: Omani. Date of birth: {p.dob_text}.</p>
<h2>Education</h2><ul>{edu}</ul>
<h2>Experience</h2><ul>{exp}</ul>
<h2>Skills</h2>
<p>Microsoft Office, data analysis, presentation skills, teamwork, Arabic (native),
English (professional working proficiency).</p>
<h2>References</h2><p>Available on request.</p>
"""
    values: dict[str, Any] = {
        "holder_name_en": p.register_name,
        "date_of_birth": p.dob_text,
        "nationality": "Omani",
        "degrees": [
            degree_values(d, award_date=d.award_date[:4], classification=None) for d in p.degrees
        ],
    }
    if employed:
        values["employment"] = {
            "current_employer": EMPLOYER,
            "current_position": "Laboratory Technician",
            "branch": BRANCH,
        }
    return Page(html, A4, "CV", values, traps={"institution": [EMPLOYER]} if employed else {})


def degree_cert(p: Person, d: Degree) -> Page:
    gpa = f"<p class='c'>with a cumulative GPA of {d.gpa}</p>" if d.gpa else ""
    cls = f"<p class='c'>with <b>{d.classification}</b></p>" if d.classification else ""
    html = f"""
<h1>{d.institution}</h1>
<p class="c small">{d.country_name}</p>
<br/>
<p class="c">This is to certify that</p>
<h2>{p.register_name}</h2>
<p class="c">having fulfilled all the requirements prescribed, has conferred the degree of</p>
<h2>{d.title}</h2>
<p class="c">in <b>{d.major}</b></p>
{cls}{gpa}
<p class="c">Awarded on {d.award_date_text}</p>
<br/><br/>
<p>Registrar &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; President</p>
"""
    values = {"holder_name_en": p.register_name, "degrees": [degree_values(d)]}
    return Page(html, A4, "DEGREE_CERTIFICATE", values)


def arabic_bachelor_cert(p: Person) -> Page:
    """15 June 2018 is 1 Shawwal 1439 in the Umm al-Qura calendar."""
    college, major = "كلية نورثباي للعلوم التطبيقية", "تقنية المعلومات"
    gregorian, hijri, issued = "١٥/٠٦/٢٠١٨", "٠١/١٠/١٤٣٩", "٢٠/٠٨/٢٠١٨"
    html = f"""
<p class="arc"><b>سلطنة عمان</b></p>
<p class="arc"><b>{college}</b></p>
<br/>
<p class="arc" style="font-size:20pt"><b>شهادة البكالوريوس</b></p>
<br/>
<p class="ar">تشهد {college} بأن الطالبة: <b>{p.name_ar}</b></p>
<p class="ar">قد أتمت بنجاح جميع متطلبات الحصول على درجة البكالوريوس في تخصص {major}</p>
<p class="ar">بتقدير جيد جداً والمعدل التراكمي ٣٫٢٥ من ٤٫٠٠</p>
<p class="ar">تاريخ التخرج: {hijri} هـ</p>
<p class="ar">الموافق: {gregorian} م</p>
<br/>
<p class="ar">تاريخ الإصدار: {issued} م</p>
<br/><br/>
<p class="ar">عميد الكلية</p>
"""
    values = {
        "holder_name_ar": p.name_ar,
        "degrees": [
            {
                "degree_level": "BACHELOR",
                "degree_title": "البكالوريوس",
                "major": major,
                "institution": college,
                "institution_country": "سلطنة عمان",
                "award_date": gregorian,
                "gpa": "٣٫٢٥",
                "gpa_scale": "٤٫٠٠",
                "classification": "جيد جداً",
            }
        ],
    }
    return Page(
        html, A4, "DEGREE_CERTIFICATE", values,
        also_printed={"award_date": [hijri]}, traps={"award_date": [issued]},
    )  # fmt: skip


def semester_results(gpa: str) -> list[str]:
    """Six semester results that differ from the cumulative ``gpa`` ('3.42' or '82%')."""
    if gpa.endswith("%"):
        return [f"{int(gpa[:-1]) + o}%" for o in PERCENT_OFFSETS]
    return [f"{float(gpa) + o:.2f}" for o in GPA_OFFSETS]


def transcript(
    p: Person, d: Degree, n_pages: int, label: str, gpa: str, classification: str | None = None,
    out_of_4: str | None = None, beside: bool = False,
) -> list[Page]:  # fmt: skip
    """``out_of_4``: the same result out of 4, printed on its own line or ``beside`` ``gpa``."""
    level_word = {"BACHELOR": "Undergraduate", "MASTER": "Postgraduate", "PHD": "Doctoral"}[d.level]
    percent = gpa.endswith("%")
    results = semester_results(gpa)
    per_semester = len(COURSES) // len(results)
    per_page = len(results) // n_pages
    final = f"{label}: {gpa}" + ("" if percent else " out of 4.00")
    if out_of_4 and beside:
        final += f" ({out_of_4} / 4.00)"
    elif out_of_4:
        final += f"</b></p><p><b>Cumulative GPA (CGPA): {out_of_4} out of 4.00"
    if classification:
        final += f" ({classification})"
    pages = []
    for pi in range(n_pages):
        rows = ""
        shown = results[pi * per_page : (pi + 1) * per_page]
        for si, result in enumerate(shown, start=pi * per_page):
            for ci in range(si * per_semester, (si + 1) * per_semester):
                title = COURSES[ci].format(m=d.major)
                code = f"{d.code_prefix}{100 + ci * 7}"
                rows += (
                    f"<tr><td>{code}</td><td>{title}</td><td>3</td><td>{GRADES[ci % 10]}</td></tr>"
                )
            word = "Average" if percent else "GPA"
            rows += f"<tr><td></td><td><b>Semester {si + 1} {word}</b></td><td>9</td><td><b>{result}</b></td></tr>"
        last = pi == n_pages - 1
        tail = (
            f"<p><b>{final}</b></p><p>Total Credit Hours Earned: {len(COURSES) * 3}</p>"
            f"<p>Degree: {d.title} in {d.major} &nbsp; Graduation Date: {d.award_date_text}</p>"
            if last
            else "<p>Continued on next page</p>"
        )
        html = f"""
<h1>{d.institution}</h1>
<h2>Academic Transcript &ndash; {level_word} Academic Record</h2>
<p>Student Name: {p.register_name} &nbsp; Student ID: {p.student_no}</p>
<p>Programme: {d.title} in {d.major} &nbsp; Page {pi + 1} of {n_pages}</p>
<table><tr><th>Course Code</th><th>Course Title</th><th>Credit Hours</th><th>Grade</th></tr>
{rows}</table>
{tail}
"""
        degree = degree_values(
            d,
            institution_country=None,
            award_date=d.award_date_text if last else None,
            gpa=(out_of_4 or gpa) if last else None,
            gpa_scale="4.00" if last and (out_of_4 or not percent) else None,
            classification=classification if last else None,
        )
        values = {
            "holder_name_en": p.register_name,
            "other_id_numbers": [p.student_no],
            "degrees": [degree],
        }
        traps = {"civil_id_number": [p.student_no], "gpa": shown}
        if out_of_4 and last:
            traps["gpa"] = [*shown, gpa]
        pages.append(Page(html, A4, "TRANSCRIPT", values, traps=traps))
    return pages


def equivalency(p: Person, d: Degree, ref: str, date_text: str, grade: str | None) -> Page:
    level = {"BACHELOR": "Bachelor's", "MASTER": "Master's", "PHD": "Doctoral"}[d.level]
    html = f"""
<p class="arc"><b>سلطنة عمان - وزارة التعليم العالي والبحث العلمي والابتكار</b></p>
<p class="c"><b>Sultanate of Oman &ndash; Ministry of Higher Education, Research and Innovation</b></p>
<p class="c">Directorate of Recognition and Equivalency of Qualifications</p>
<h1>Equivalency Decision</h1>
<p class="arc">قرار معادلة مؤهل دراسي</p>
<p>Decision No.: {ref} &nbsp; &nbsp; Date: {date_text}</p>
<p>Holder: {p.register_name} &nbsp; Civil Number: {p.civil_id}</p>
<p>Qualification: {d.title} in {d.major}</p>
<p>Awarding institution: {d.institution}, {d.country_name}</p>
<p>The above qualification is equated to: <b>{level} degree</b>
in {d.major}. Equivalent grade: {grade or "Not stated"}.</p>
<br/><p>Director of Recognition and Equivalency</p>
"""
    degree = degree_values(d, award_date=None, gpa=None, gpa_scale=None, classification=grade)
    values = {
        "holder_name_en": p.register_name,
        "civil_id_number": p.civil_id,
        "degrees": [degree],
        "equivalency": {"decision_date": date_text, "decision_reference": ref},
    }
    return Page(html, A4, "EQUIVALENCY", values, traps={"award_date": [date_text]})


def graduation_notice(p: Person, d: Degree, title_ar: str, major_ar: str) -> Page:
    """English and Arabic on one page, with the student number beside the civil number."""
    gpa, scale = _gpa_parts(d.gpa)
    college_ar, issued = "كلية نورثباي للعلوم التطبيقية", "02/08/2023"
    html = f"""
<h1>{d.institution}</h1>
<p class="arc"><b>{college_ar}</b></p>
<p class="c">Office of Admissions and Registration</p>
<h2>Graduation Notification</h2>
<p class="arc"><b>إشعار تخرج</b></p>
<table>
<tr><th>Item</th><th>Details</th><th class="arc">البيان</th></tr>
<tr><td>Name</td><td>{p.register_name}</td><td class="ar">{p.name_ar}</td></tr>
<tr><td>Student Number</td><td>{p.student_no}</td><td class="ar">الرقم الجامعي</td></tr>
<tr><td>Civil Number</td><td>{p.civil_id}</td><td class="ar">الرقم المدني</td></tr>
<tr><td>Degree</td><td>{d.title}</td><td class="ar">{title_ar}</td></tr>
<tr><td>Major</td><td>{d.major}</td><td class="ar">{major_ar}</td></tr>
<tr><td>Graduation Date</td><td>{d.award_date_text}</td><td class="ar">تاريخ التخرج</td></tr>
<tr><td>Cumulative GPA</td><td>{gpa} out of {scale}</td><td class="ar">المعدل التراكمي</td></tr>
<tr><td>Date of Issue</td><td>{issued}</td><td class="ar">تاريخ الإصدار</td></tr>
</table>
<p>The student named above has completed all the requirements for the degree. The official
certificate will be issued at the graduation ceremony.</p>
<p class="ar">أكملت الطالبة المذكورة أعلاه جميع متطلبات التخرج</p>
<br/><p>Registrar</p>
"""
    values = {
        "holder_name_en": p.register_name,
        "holder_name_ar": p.name_ar,
        "civil_id_number": p.civil_id,
        "other_id_numbers": [p.student_no],
        "degrees": [degree_values(d, institution_country=None)],
    }
    also = {"degree_title": [title_ar], "major": [major_ar], "institution": [college_ar]}
    traps = {"civil_id_number": [p.student_no], "award_date": [issued]}
    return Page(html, A4, "GRADUATION_LETTER", values, also, traps)


def two_degree_letter(p: Person, first: Degree, second: Degree) -> Page:
    """A completion letter that lists the earlier degree beside the new one."""
    issued = "09/09/2019"
    rows = "".join(
        f"<tr><td>{d.title}</td><td>{d.major}</td><td>{d.institution}, {d.country_name}</td>"
        f"<td>{d.award_date_text}</td><td>{d.gpa}</td></tr>"
        for d in (first, second)
    )
    html = f"""
<h1>{second.institution}</h1>
<p class="c">Graduate School</p>
<br/>
<p>Date of issue: {issued}</p>
<p><b>To Whom It May Concern</b></p>
<p>This is to certify that <b>{p.register_name}</b> (Student ID {p.student_no}) has completed the
requirements for the degree of {second.title}. The degrees on our record for this graduate are:</p>
<table><tr><th>Degree</th><th>Major</th><th>Awarded by</th><th>Date awarded</th><th>Final GPA</th></tr>
{rows}</table>
<br/><p>Dean of the Graduate School</p>
"""
    values = {
        "holder_name_en": p.register_name,
        "other_id_numbers": [p.student_no],
        "degrees": [degree_values(first), degree_values(second)],
    }
    traps = {"civil_id_number": [p.student_no], "award_date": [issued]}
    return Page(html, A4, "GRADUATION_LETTER", values, traps=traps)


def ielts_trf(
    p: Person, bands: tuple[str, str, str, str, str], ukvi: bool, trf: str, date_text: str
) -> Page:
    first, family = p.register_name.upper().split(" ", 1)
    candidate = f"00{p.app_no[-4:]}"
    ukvi_line = "<p class='c'><b>IELTS for UKVI</b></p>" if ukvi else ""
    lst, rd, wr, sp, ov = bands
    html = f"""
<h1>IELTS</h1>
<h2>Test Report Form</h2>
{ukvi_line}
<p class="c">ACADEMIC</p>
<table><tr><td>Centre Number</td><td>XX901</td><td>Date</td><td>{date_text}</td>
<td>Candidate Number</td><td>{candidate}</td></tr></table>
<p><b>Candidate Details</b></p>
<table><tr><td>Family Name</td><td><b>{family}</b></td></tr></table>
<p></p>
<table><tr><td>First Name(s)</td><td><b>{first}</b></td></tr></table>
<p></p>
<table><tr><td>Date of Birth</td><td>{p.dob_text}</td><td>Sex (M/F)</td><td>{p.sex}</td></tr>
<tr><td>Country or Region of Origin</td><td>OMAN</td><td>Country of Nationality</td><td>OMAN</td></tr>
</table>
<p><b>Test Results</b></p>
<table><tr><th>Listening</th><th>Reading</th><th>Writing</th><th>Speaking</th>
<th>Overall Band Score</th><th>CEFR Level</th></tr>
<tr><td>{lst}</td><td>{rd}</td><td>{wr}</td><td>{sp}</td><td><b>{ov}</b></td><td>B2</td></tr>
</table>
<br/>
<p>Test Report Form Number: {trf}</p>
<p class="small">Administrator Comments: none. Validation stamp: test centre XX901.</p>
"""
    test = {
        "name": "IELTS",
        "overall": ov,
        "listening": lst,
        "reading": rd,
        "writing": wr,
        "speaking": sp,
        "test_date": date_text,
        "module": "ACADEMIC",
        "is_ukvi": "IELTS for UKVI" if ukvi else None,
    }
    values = {
        "holder_name_en": f"{first} {family}",
        "other_id_numbers": [candidate],
        "date_of_birth": p.dob_text,
        "nationality": "OMAN",
        "english_test": _prune(test),
    }
    traps = {"civil_id_number": [candidate], "date_of_birth": [date_text]}
    return Page(html, A4, "IELTS_TRF", values, traps=traps)


def toefl_report(p: Person, scores: tuple[str, str, str, str, str], date_text: str) -> Page:
    """Invented layout. Four sections of 0 to 30 and a total of 0 to 120."""
    number = f"0000 0000 00{p.app_no[-4:]}"
    rd, lst, sp, wr, total = scores
    html = f"""
<h1>TOEFL iBT</h1>
<h2>Test Taker Score Report</h2>
<p>Name: <b>{p.register_name}</b></p>
<p>Appointment Number: {number}</p>
<p>Date of Birth: {p.dob_text} &nbsp; Sex: {p.sex}</p>
<p>Test Date: {date_text} &nbsp; Test Centre: XX901</p>
<table><tr><th>Section</th><th>Score</th><th>Score range</th></tr>
<tr><td>Reading</td><td>{rd}</td><td>0 to 30</td></tr>
<tr><td>Listening</td><td>{lst}</td><td>0 to 30</td></tr>
<tr><td>Speaking</td><td>{sp}</td><td>0 to 30</td></tr>
<tr><td>Writing</td><td>{wr}</td><td>0 to 30</td></tr>
<tr><td><b>Total Score</b></td><td><b>{total}</b></td><td>0 to 120</td></tr></table>
"""
    values = {
        "holder_name_en": p.register_name,
        "other_id_numbers": [number],
        "date_of_birth": p.dob_text,
        "english_test": {
            "name": "TOEFL iBT",
            "overall": total,
            "listening": lst,
            "reading": rd,
            "writing": wr,
            "speaking": sp,
            "test_date": date_text,
        },
    }
    return Page(html, A4, "TOEFL_REPORT", values, traps={"date_of_birth": [date_text]})


def pte_report(p: Person, scores: tuple[str, str, str, str, str], date_text: str) -> Page:
    """Invented layout. The readers have no page type for this test, so it is OTHER_CERT."""
    number = f"PTE0009{p.app_no}"
    lst, rd, sp, wr, total = scores
    html = f"""
<h1>PTE Academic</h1>
<h2>Pearson Test of English Academic &ndash; Score Report</h2>
<p>Name: <b>{p.register_name}</b></p>
<p>Test Taker ID: {number}</p>
<p>Date of Birth: {p.dob_text}</p>
<p>Test Date: {date_text} &nbsp; Test Centre: XX901</p>
<h2>Overall Score: {total}</h2>
<table><tr><th>Communicative Skill</th><th>Score</th></tr>
<tr><td>Listening</td><td>{lst}</td></tr><tr><td>Reading</td><td>{rd}</td></tr>
<tr><td>Speaking</td><td>{sp}</td></tr><tr><td>Writing</td><td>{wr}</td></tr></table>
<p class="small">Scores are reported on a scale from 10 to 90.</p>
"""
    values = {
        "holder_name_en": p.register_name,
        "other_id_numbers": [number],
        "date_of_birth": p.dob_text,
        "english_test": {
            "name": "PTE Academic",
            "overall": total,
            "listening": lst,
            "reading": rd,
            "writing": wr,
            "speaking": sp,
            "test_date": date_text,
        },
    }
    return Page(html, A4, "OTHER_CERT", values, traps={"date_of_birth": [date_text]})


def icdl_cert(p: Person) -> Page:
    number, centre, date_text = f"ICDL-XX-{p.app_no}", "Northbay Skills Centre", "11/03/2022"
    html = f"""
<h1>ICDL</h1>
<h2>Certificate of Achievement</h2>
<br/>
<p class="c">This is to certify that</p>
<h2>{p.register_name}</h2>
<p class="c">has successfully completed the ICDL Workforce modules:</p>
<p class="c">Computer Essentials &bull; Online Essentials &bull; Word Processing &bull;
Spreadsheets &bull; Presentation</p>
<p class="c">Training Centre: {centre} (invented) &nbsp; Date: {date_text}</p>
<p class="c">Certificate No.: {number}</p>
"""
    values = {"holder_name_en": p.register_name, "other_id_numbers": [number]}
    traps = {"institution": [centre], "award_date": [date_text]}
    return Page(html, A4, "OTHER_CERT", values, traps=traps)


# ---------------------------------------------------------------------------
# Applicants
# ---------------------------------------------------------------------------


def _deg(level: str, major: str, inst: str, **kw: Any) -> Degree:
    title = kw.pop(
        "title",
        {
            "BACHELOR": "Bachelor of Science",
            "MASTER": "Master of Science",
            "PHD": "Doctor of Philosophy",
        }[level],
    )
    country, cname = {
        NORTHBAY: ("OM", "Sultanate of Oman"),
        WEXMOOR: ("GB", "United Kingdom"),
        KINABALU: ("MY", "Malaysia"),
        COOLABAH: ("AU", "Australia"),
        MAPLECREST: ("CA", "Canada"),
    }[inst]
    return Degree(
        level=level,
        title=title,
        major=major,
        institution=inst,
        country=country,
        country_name=cname,
        **kw,
    )


def people() -> list[Person]:
    a1 = Person(
        "900101", "LECTURER_PREP", "Hamad  Saif Al Wardi", "Hamad Saif Al Wardi",
        "حمد سيف الوردي", "99000101", "2001-03-14", "14/03/2001", "M",
        "Lecturer Preparing", "LP-CS-01", "Computer Science", "7",
    )  # fmt: skip
    a1.degrees = [
        _deg("BACHELOR", "Computer Science", NORTHBAY, award_date="2023-06-20",
             award_date_text="20 June 2023", gpa="3.42 / 4.00", code_prefix="CS"),
    ]  # fmt: skip
    a2 = Person(
        "900102", "LECTURER_PREP", "Maryam Khalfan Al Sinawi", "Maryam Khalfan Al Sinawi",
        "مريم خلفان السناوي", "99000102", "1999-11-02", "02/11/1999", "F",
        "Lecturer Preparing", "LP-ACC-01", "Accounting", "6.5", register_id="99000120",
    )  # fmt: skip
    a2.degrees = [
        _deg("BACHELOR", "Accounting", NORTHBAY, title="Bachelor of Business Administration",
             award_date="2022-07-01", award_date_text="1 July 2022", gpa="2.85 / 4.00",
             code_prefix="ACC"),
    ]  # fmt: skip
    a3 = Person(
        "900103", "LECTURER_PREP", "Aisha Salim Al Kindi", "Aisha Salim Al Kindi",
        "عائشة سالم الكندي", "99000103", "1995-08-31", "31/08/1995", "F",
        "Lecturer Preparing", "LP-IT-01", "Information Technology", None,
    )  # fmt: skip
    a3.degrees = [
        _deg("BACHELOR", "Information Technology", NORTHBAY, award_date="2018-06-15",
             award_date_text="15 June 2018", gpa="3.25 / 4.00", code_prefix="IT"),
    ]  # fmt: skip
    a4 = Person(
        "900104", "LECTURER_PREP", "Yousuf Ali Al Maqbali", "Yousuf Ali Al Maqbali",
        "يوسف علي المقبالي", "99000104", "2000-05-10", "10/05/2000", "M",
        "Lecturer Preparing", "LP-ME-01", "Mechanical Engineering", None,
    )  # fmt: skip
    a4.degrees = [
        _deg("BACHELOR", "Mechanical Engineering", WEXMOOR,
             title="Bachelor of Engineering (Honours)", award_date="2024-07-12",
             award_date_text="12 July 2024", gpa=None,
             classification="First Class Honours", code_prefix="MEC"),
    ]  # fmt: skip
    a5 = Person(
        "900105", "LECTURER_PREP", "Shamsa Hilal Al Mamari", "Shamsa Hilal Al Mamari",
        "شمسة هلال المعمري", "99000105", "1998-01-22", "22/01/1998", "F",
        "Lecturer Preparing", "LP-ENG-01", "English Language Education", "6.5",
    )  # fmt: skip
    a5.degrees = [
        _deg("BACHELOR", "English Language Education", NORTHBAY, title="Bachelor of Education",
             award_date="2023-06-25", award_date_text="25 June 2023", gpa="3.10 / 4.00",
             code_prefix="ENG"),
    ]  # fmt: skip
    a6 = Person(
        "900106", "INTERNAL_REPLACEMENT", "Khalid Rashid Al Shidi", "Khalid Rashid Al Shidi",
        "خالد راشد الشيدي", "99000106", "1985-08-29", "29/08/1985", "M",
        "Lecturer", "IR-MATH-01", "Mathematics", "6",
    )  # fmt: skip
    a6.degrees = [
        _deg("BACHELOR", "Mathematics", NORTHBAY, award_date="2007-06-30",
             award_date_text="30 June 2007", gpa="82%", code_prefix="MTH"),
        _deg("MASTER", "Applied Mathematics", KINABALU, award_date="2014-03-15",
             award_date_text="15 March 2014", gpa="3.00 / 4.00", code_prefix="AMA"),
    ]  # fmt: skip
    a7 = Person(
        "900107", "INTERNAL_REPLACEMENT", "Mohamed Saeed Al Ghafri", "Mohammed Saeed Al Ghafri",
        "محمد سعيد الغافري", "99000107", "1980-02-17", "17/02/1980", "M",
        "Assistant Professor", "IR-CHEM-01", "Chemistry", "6.5",
    )  # fmt: skip
    a7.degrees = [
        _deg("BACHELOR", "Chemistry", NORTHBAY, award_date="2002-06-28",
             award_date_text="28 June 2002", gpa="3.60 / 4.00", code_prefix="CHE"),
        _deg("MASTER", "Chemistry", KINABALU, award_date="2008-09-01",
             award_date_text="1 September 2008", gpa="3.70 / 4.00", code_prefix="CHM"),
        _deg("PHD", "Analytical Chemistry", WEXMOOR, award_date="2016-11-20",
             award_date_text="20 November 2016", gpa=None, code_prefix="ACH"),
    ]  # fmt: skip
    a8 = Person(
        "900108", "INTERNAL_REPLACEMENT", "Huda Abdullah Al Rawahi", "Huda Abdullah Al Rawahi",
        "هدى عبدالله الرواحي", "99000108", "1990-12-05", "05/12/1990", "F",
        "Lecturer", "IR-ENG-01", "English Language", "7",
    )  # fmt: skip
    a8.degrees = [
        _deg("BACHELOR", "English Language", NORTHBAY, title="Bachelor of Arts",
             award_date="2012-06-20", award_date_text="20 June 2012", gpa="3.30 / 4.00",
             code_prefix="ENL"),
        _deg("MASTER", "Teaching English to Speakers of Other Languages", KINABALU,
             title="Master of Arts", award_date="2019-08-30", award_date_text="30 August 2019",
             gpa="3.50 / 4.00", code_prefix="TSL"),
    ]  # fmt: skip
    # Added for the rules (Phase 5). Register row 9 belongs to nobody, so these start at 10.
    b10 = Person(
        "900110", "LECTURER_PREP", "Salma Nasser Al Hinai", "Salma Nasser Al Hinai",
        "سلمى ناصر الهنائي", "99000110", "2000-04-03", "03/04/2000", "F",
        "Lecturer Preparing", "LP-CS-01", "Computer Science", "6",
    )  # fmt: skip
    b10.degrees = [
        _deg("BACHELOR", "Computer Science", NORTHBAY, award_date="2022-06-22",
             award_date_text="22 June 2022", gpa="3.50 / 4.00", code_prefix="CS"),
    ]  # fmt: skip
    b11 = Person(
        "900111", "LECTURER_PREP", "Tariq Humaid Al Jabri", "Tariq Humaid Al Jabri",
        "طارق حميد الجابري", "99000111", "1999-12-19", "19/12/1999", "M",
        "Lecturer Preparing", "LP-PHY-01", "Physics", None,
    )  # fmt: skip
    b11.degrees = [
        _deg("BACHELOR", "Physics", KINABALU, award_date="2023-10-05",
             award_date_text="5 October 2023", gpa="3.30 / 4.00", code_prefix="PHY"),
    ]  # fmt: skip
    b12 = Person(
        "900112", "LECTURER_PREP", "Laila Said Al Farsi", "Laila Said Al Farsi",
        "ليلى سعيد الفارسي", "99000112", "1998-02-11", "11/02/1998", "F",
        "Lecturer Preparing", "LP-BIO-01", "Biology", "7",
    )  # fmt: skip
    b12.degrees = [
        _deg("BACHELOR", "Biology", WEXMOOR, award_date="2022-07-15",
             award_date_text="15 July 2022", gpa="3.40 / 4.00", code_prefix="BIO"),
    ]  # fmt: skip
    b13 = Person(
        "900113", "INTERNAL_REPLACEMENT", "Badr Sultan Al Harthy", "Badr Sultan Al Harthy",
        "بدر سلطان الحارثي", "99000113", "1985-08-28", "28/08/1985", "M",
        "Lecturer", "IR-PHY-01", "Physics", "7",
    )  # fmt: skip
    b13.degrees = [
        _deg("BACHELOR", "Physics", NORTHBAY, award_date="2008-06-28",
             award_date_text="28 June 2008", gpa="3.20 / 4.00", code_prefix="PHY"),
        _deg("MASTER", "Physics", NORTHBAY, award_date="2016-06-30",
             award_date_text="30 June 2016", gpa="3.45 / 4.00", code_prefix="PHM"),
    ]  # fmt: skip
    b14 = Person(
        "900114", "INTERNAL_REPLACEMENT", "Zainab Mubarak Al Balushi", "Zainab Mubarak Al Balushi",
        "زينب مبارك البلوشي", "99000114", "1991-07-09", "09/07/1991", "F",
        "Lecturer", "IR-BIO-01", "Biology", None,
    )  # fmt: skip
    b14.degrees = [
        _deg("BACHELOR", "Biology", COOLABAH, award_date="2013-12-06",
             award_date_text="6 December 2013", gpa="78%", code_prefix="BIO"),
        _deg("MASTER", "Biology", MAPLECREST, award_date="2017-06-09",
             award_date_text="9 June 2017", gpa="82%", code_prefix="BIM"),
    ]  # fmt: skip
    b15 = Person(
        "900115", "LECTURER_PREP", "Majid Hamood Al Riyami", "Majid Hamood Al Riyami",
        "ماجد حمود الريامي", "99000115", "2001-10-23", "23/10/2001", "M",
        "Lecturer Preparing", "LP-CS-01", "Computer Science", None,
    )  # fmt: skip
    b15.degrees = [
        _deg("BACHELOR", "Computer Science", WEXMOOR, award_date="2024-07-10",
             award_date_text="10 July 2024", gpa=None,
             classification="Upper Second Class Honours", code_prefix="CSC"),
    ]  # fmt: skip
    # Omani transcripts that print a percentage and the same result out of 4.
    b16 = Person(
        "900116", "LECTURER_PREP", "Noor Yahya Al Rashdi", "Noor Yahya Al Rashdi",
        "نور يحيى الراشدي", "99000116", "2000-05-17", "17/05/2000", "F",
        "Lecturer Preparing", "LP-CHE-01", "Chemistry", None,
    )  # fmt: skip
    b16.degrees = [
        _deg("BACHELOR", "Chemistry", NORTHBAY, award_date="2023-06-21",
             award_date_text="21 June 2023", gpa="82%", code_prefix="CHE"),
    ]  # fmt: skip
    b17 = Person(
        "900117", "LECTURER_PREP", "Faisal Amur Al Habsi", "Faisal Amur Al Habsi",
        "فيصل عامر الحبسي", "99000117", "1999-09-08", "08/09/1999", "M",
        "Lecturer Preparing", "LP-MTH-01", "Mathematics", None,
    )  # fmt: skip
    b17.degrees = [
        _deg("BACHELOR", "Mathematics", NORTHBAY, award_date="2022-06-22",
             award_date_text="22 June 2022", gpa="70%", code_prefix="MTH"),
    ]  # fmt: skip
    return [a1, a2, a3, a4, a5, a6, a7, a8, b10, b11, b12, b13, b14, b15, b16, b17]


def register_sno(p: Person) -> int:
    return int(p.app_no) - 900100


UNREGISTERED_ROW = {
    "Sno": 9,
    "Candidate Name": "Nasra Juma Al Hadhrami",
    "ID": "99000109",
    "Country": "Oman",
    "English": "6.5",
    "JobCode": "LP-BIO-01",
    "Specialization": "Biology",
    "JobType": "Lecturer Preparing",
    "Program Code": "LECTURER_PREP",
}

# ---------------------------------------------------------------------------
# Upload set per applicant
# ---------------------------------------------------------------------------


@dataclass
class Upload:
    slot: str | None  # Bachelor, Bachelor_Tanscript_, Master, Master_Tanscript_, IELTS, or None
    original: str
    data: bytes
    real_format: str  # pdf | jpeg | png
    segments: list[dict[str, Any]]  # [{"pages": [1, 2], "doc_type": "..."}]
    pages: list[Page]  # what each page shows, for the page labels
    text_layer: bool = False
    flags: list[str] = field(default_factory=list)  # expected Stage 0 and Stage 3 flags
    scenarios: list[str] = field(default_factory=list)
    note: str = ""
    raw_name: str | None = None  # use as the whole file name (unparsable case)


def seg(doc_type: str, *pages: int) -> dict[str, Any]:
    return {"pages": list(pages) or [1], "doc_type": doc_type}


def text_upload(slot: str | None, name: str, page: Page, doc_type: str, **kw: Any) -> Upload:
    return Upload(slot, name, text_pdf([page]), "pdf", [seg(doc_type)], [page], True, **kw)


def scan_upload(
    slot: str | None, name: str, pages: list[Page], seed: int, doc_type: str, **kw: Any
) -> Upload:
    """Scanned PDF whose pages all belong to one document."""
    segments = [seg(doc_type, *range(1, len(pages) + 1))]
    return Upload(slot, name, scanned_pdf(pages, seed), "pdf", segments, pages, **kw)


def uploads_for(p: Person, n: int) -> tuple[list[Upload], list[str], dict[str, Any]]:
    """Return (uploads, scenario tags, expected facts) for register row n."""
    s = int(p.app_no)  # base seed
    b = p.degrees[0]
    facts: dict[str, Any] = {"dob": p.dob, "civil_id": p.civil_id, "nationality": "OM"}
    up: list[Upload] = []
    front = id_card(p)
    cgpa = "Cumulative GPA (CGPA)"
    bt, mt = "Bachelor_Tanscript_", "Master_Tanscript_"

    def id_jpg(orig: str = "civil_id.jpg") -> Upload:
        img = scanned_image(front, s + 1, dpi=300).convert("RGB")
        return Upload(None, orig, jpeg_bytes(img), "jpeg", [seg("NATIONAL_ID")], [front])

    if n == 1:
        card = [front, id_card_back(p)]
        trf = ielts_trf(p, ("7.5", "7.0", "6.5", "6.5", "7.0"), True, "24XX900101HAMS001A",
                        "18/01/2025")  # fmt: skip
        up = [
            Upload(None, "civil_id.pdf", scanned_pdf(card, s + 1, dpi=300), "pdf",
                   [seg("NATIONAL_ID", 1, 2)], card, scenarios=["id_card_back_with_mrz"]),
            text_upload(None, "CV.pdf", cv_page(p, False), "CV"),
            text_upload("Bachelor", "Bachelor_Certificate.pdf", degree_cert(p, b), "BACHELOR_CERT",
                        scenarios=["english_certificate"]),
            scan_upload(bt, "transcript.pdf", transcript(p, b, 2, cgpa, "3.42"), s + 2,
                        "BACHELOR_TRANSCRIPT",
                        scenarios=["transcript_semester_and_cumulative_gpa"]),
            scan_upload("IELTS", "IELTS.PDF", [trf], s + 3, "IELTS_TRF",
                        scenarios=["ielts_candidate_number_and_name_boxes"]),
        ]  # fmt: skip
        tags = ["clean_case", "text_layer_pdf", "scanned_pdf", "double_space_folder",
                "uppercase_extension"]  # fmt: skip
        facts.update(bachelor_gpa="3.42/4.00", ielts_overall=7.0, ielts_ukvi=True)
    elif n == 2:
        cert_page = degree_cert(p, b)
        idp = phone_photo(front, s + 1, dpi=300)
        cert = phone_photo(cert_page, s + 2)
        up = [
            # EXIF orientation 6: stored pixels rotated 90 deg CCW; viewer rotates back.
            Upload(None, "ID.JPG", jpeg_bytes(idp.rotate(90, expand=True), 80, orientation=6),
                   "jpeg", [seg("NATIONAL_ID")], [front], note="phone photo, EXIF orientation 6"),
            # Upside down with no EXIF tag: needs orientation detection.
            Upload("Bachelor", "certificate.jpg", jpeg_bytes(cert.rotate(180), 80), "jpeg",
                   [seg("BACHELOR_CERT")], [cert_page],
                   note="phone photo, rotated 180, no EXIF"),
            scan_upload(bt, "transcript.pdf", transcript(p, b, 2, cgpa, "2.85"), s + 3,
                        "BACHELOR_TRANSCRIPT"),
            scan_upload("IELTS", "ICDL.pdf", [icdl_cert(p)], s + 4, "OTHER_CERT",
                        flags=["misfiled"], scenarios=["misfiled_icdl_in_ielts_slot"],
                        note="ICDL certificate uploaded in the IELTS slot"),
            scan_upload(None, "cv.pdf", [cv_page(p, False)], s + 5, "CV"),
        ]  # fmt: skip
        tags = ["rotated_phone_photo", "exif_orientation", "no_english_proof",
                "register_id_mismatch"]  # fmt: skip
        facts.update(bachelor_gpa="2.85/4.00", register_id="99000120")
    elif n == 3:
        cert_page = arabic_bachelor_cert(p)
        cert = scanned_image(cert_page, s + 1)
        trf = ielts_trf(p, ("6.5", "6.5", "6.0", "7.0", "6.5"), True, "24XX900103AISK001A",
                        "05/03/2025")  # fmt: skip
        up = [
            id_jpg("بطاقة.jpg"),
            Upload("Bachelor", "شهادة_البكالوريوس.png", png_bytes(cert), "png",
                   [seg("BACHELOR_CERT")], [cert_page],
                   scenarios=["arabic_certificate_both_calendars"],
                   note="Arabic certificate, Arabic-Indic digits, Hijri and Gregorian dates"),
            scan_upload(bt, "transcript.pdf", transcript(p, b, 2, cgpa, "3.25"), s + 2,
                        "BACHELOR_TRANSCRIPT"),
            scan_upload("IELTS", "ielts_ukvi.pdf", [trf], s + 3, "IELTS_TRF"),
            Upload(None, "شهادة_مسح_ضوئي.png",
                   png_bytes(cert.transpose(Image.Transpose.ROTATE_90)), "png",
                   [seg("BACHELOR_CERT")], [cert_page], scenarios=["sideways_certificate"],
                   note="the same certificate scanned sideways: turn 90 degrees clockwise"),
        ]  # fmt: skip
        tags = ["arabic_file_name", "age_boundary_exactly_30", "ielts_boundary_6_5"]
        facts.update(bachelor_gpa="3.25/4.00", ielts_overall=6.5, ielts_ukvi=True,
                     age_on_2025_08_31=30)  # fmt: skip
    elif n == 4:
        combined = [
            equivalency(p, b, "EQ/2024/7731", "03/10/2024", "Excellent"),
            *transcript(p, b, 2, "Final Weighted Average", "72%", "First Class Honours"),
        ]
        id_png = scanned_image(front, s + 1, dpi=300)
        up = [
            Upload(None, "id_card.png", png_bytes(id_png), "png", [seg("NATIONAL_ID")], [front]),
            text_upload("Bachelor", "BEng_certificate.pdf", degree_cert(p, b), "BACHELOR_CERT"),
            Upload(bt, "equivalency_and_transcript.pdf", scanned_pdf(combined, s + 2), "pdf",
                   [seg("EQUIVALENCY", 1), seg("BACHELOR_TRANSCRIPT", 2, 3)], combined,
                   flags=["multi_document_file"]),
            text_upload(None, "CV.pdf", cv_page(p, False), "CV"),
        ]  # fmt: skip
        tags = ["combined_equivalency_and_transcript", "uk_graduate_english_exempt",
                "uk_class_no_gpa"]  # fmt: skip
        facts.update(bachelor_country="GB", bachelor_award_date=b.award_date,
                     bachelor_gpa=None, has_equivalency=True)  # fmt: skip
    elif n == 5:
        notice = graduation_notice(p, b, "بكالوريوس التربية", "تربية اللغة الإنجليزية")
        letter = scanned_pdf([notice], s + 1)
        small = small_image(front, s + 1, 360).convert("RGB")
        trf = ielts_trf(p, ("6.5", "6.5", "6.0", "6.5", "6.5"), False, "24XX900105SHAM001A",
                        "20/11/2024")  # fmt: skip
        up = [
            Upload(None, "civil_id.jpg", jpeg_bytes(small, 85), "jpeg", [seg("NATIONAL_ID")],
                   [front], flags=["low_resolution"], scenarios=["very_small_id_card"]),
            Upload("Bachelor", "graduation_notice.pdf", letter, "pdf", [seg("GRADUATION_LETTER")],
                   [notice], scenarios=["bilingual_graduation_notice"]),
            Upload(bt, "graduation_notice.pdf", letter, "pdf", [seg("GRADUATION_LETTER")],
                   [notice], flags=["duplicate", "misfiled"],
                   note="same bytes as the Bachelor slot upload; a letter in the transcript slot"),
            scan_upload("IELTS", "IELTS_result.pdf", [trf], s + 2, "IELTS_TRF"),
        ]  # fmt: skip
        tags = ["duplicate_upload", "missing_bachelor_transcript", "ielts_not_ukvi"]
        facts.update(bachelor_gpa="3.10/4.00", ielts_overall=6.5, ielts_ukvi=False)
    elif n == 6:
        m = p.degrees[1]
        cert_page = degree_cert(p, b)
        trf = ielts_trf(p, ("6.0", "6.0", "5.5", "6.5", "6.0"), False, "25XX900106KHAS001A",
                        "09/02/2025")  # fmt: skip
        up = [
            id_jpg(),
            text_upload(None, "CV.pdf", cv_page(p, True), "CV"),
            Upload("Bachelor", "bachelor.pdf", oversized_pdf(cert_page, s + 1), "pdf",
                   [seg("BACHELOR_CERT")], [cert_page], scenarios=["oversized_pdf_page"]),
            scan_upload(bt, "bachelor_transcript.pdf",
                        transcript(p, b, 2, "Cumulative Average", "82%"), s + 2,
                        "BACHELOR_TRANSCRIPT"),
            text_upload("Master", "master.pdf", degree_cert(p, m), "MASTER_CERT"),
            scan_upload(mt, "master_transcript.pdf", transcript(p, m, 1, cgpa, "3.00"), s + 3,
                        "MASTER_TRANSCRIPT"),
            scan_upload(None, "equivalency_master.pdf",
                        [equivalency(p, m, "EQ/2014/2210", "12/06/2014", "Good")], s + 4,
                        "EQUIVALENCY"),
            scan_upload("IELTS", "IELTS.pdf", [trf], s + 5, "IELTS_TRF"),
        ]  # fmt: skip
        tags = ["percentage_gpa_no_conversion", "gpa_boundary_3_00", "ielts_boundary_6_0",
                "age_one_day_short_of_40", "foreign_master_with_equivalency"]  # fmt: skip
        facts.update(bachelor_gpa="82%", master_gpa="3.00/4.00", ielts_overall=6.0,
                     age_on_2025_08_28=39)  # fmt: skip
    elif n == 7:
        m, d = p.degrees[1], p.degrees[2]
        cert_page = degree_cert(p, b)
        id_png = scanned_image(front, s + 1, dpi=300)
        trf = ielts_trf(p, ("6.5", "7.0", "6.0", "6.5", "6.5"), False, "25XX900107MOHG001A",
                        "14/04/2025")  # fmt: skip
        up = [
            Upload(None, "civil_id.jpg", png_bytes(id_png), "png", [seg("NATIONAL_ID")], [front],
                   flags=["format_mismatch"], note="PNG bytes with a .jpg extension"),
            text_upload(None, "CV.pdf", cv_page(p, True), "CV"),
            Upload("Bachelor", "bsc.pdf", scanned_pdf([cert_page], s + 2, pattern=True), "pdf",
                   [seg("BACHELOR_CERT")], [cert_page], scenarios=["patterned_background"]),
            scan_upload(bt, "bsc_transcript.pdf", transcript(p, b, 2, cgpa, "3.60"), s + 3,
                        "BACHELOR_TRANSCRIPT"),
            scan_upload("Master", "msc.pdf", [degree_cert(p, m)], s + 4, "MASTER_CERT"),
            scan_upload(mt, "msc_transcript.pdf", transcript(p, m, 1, cgpa, "3.70"), s + 5,
                        "MASTER_TRANSCRIPT"),
            text_upload(None, "PhD_certificate.pdf", degree_cert(p, d), "PHD_CERT"),
            scan_upload(None, "equivalency_phd.pdf",
                        [equivalency(p, d, "EQ/2017/0458", "07/05/2017", None)], s + 6,
                        "EQUIVALENCY"),
            scan_upload("IELTS", "IELTS.pdf", [trf], s + 7, "IELTS_TRF"),
        ]  # fmt: skip
        tags = ["folder_name_transliteration_variant", "extension_format_mismatch",
                "three_degrees", "no_phd_transcript"]  # fmt: skip
        facts.update(ielts_overall=6.5, phd_country="GB")
    elif n >= 10:
        return rule_case(p, n)
    else:
        m = p.degrees[1]
        good_master = text_pdf([degree_cert(p, m)])
        trf = ielts_trf(p, ("6.5", "6.5", "6.5", "7.0", "6.5"), False, "25XX900108HUDR001A",
                        "02/06/2025")  # fmt: skip
        up = [
            id_jpg(),
            Upload(None, "photo.jpg", jpeg_bytes(portrait_photo(), 85), "jpeg", [seg("PHOTO")],
                   [Page("", page_type="PHOTO")]),
            scan_upload("Bachelor", "BA.pdf", [degree_cert(p, b)], s + 1, "BACHELOR_CERT"),
            scan_upload(bt, "BA_transcript.pdf", transcript(p, b, 2, cgpa, "3.30"), s + 2,
                        "BACHELOR_TRANSCRIPT"),
            Upload("Master", "MA_certificate.pdf", good_master[: len(good_master) // 3], "pdf",
                   [seg("UNREADABLE")], [], flags=["unreadable"], note="truncated, corrupt PDF"),
            scan_upload(mt, "MA_transcript.pdf", transcript(p, m, 1, cgpa, "3.50"), s + 3,
                        "MASTER_TRANSCRIPT"),
            scan_upload(None, "", [cv_page(p, True)], s + 4, "CV", flags=["filename_unparsed"],
                        raw_name="scan 2.pdf"),
            scan_upload("IELTS", "IELTS.pdf", [trf], s + 5, "IELTS_TRF"),
            scan_upload(None, "completion_letter.pdf", [two_degree_letter(p, b, m)], s + 6,
                        "GRADUATION_LETTER", scenarios=["page_with_two_degrees"]),
        ]  # fmt: skip
        tags = ["english_related_below_7", "photo_only_page", "corrupt_pdf",
                "unparsable_file_name"]  # fmt: skip
        facts.update(ielts_overall=6.5, bachelor_gpa="3.30/4.00", master_gpa="3.50/4.00")
    return up, tags, facts


def rule_case(p: Person, n: int) -> tuple[list[Upload], list[str], dict[str, Any]]:
    """Plain documents whose values decide one rule clearly."""
    s, b, cgpa = int(p.app_no), p.degrees[0], "Cumulative GPA (CGPA)"
    facts: dict[str, Any] = {"dob": p.dob, "civil_id": p.civil_id, "nationality": "OM"}
    front = id_card(p)
    card = scanned_image(front, s + 1, dpi=300).convert("RGB")

    def papers(d: Degree, slot: str, seed: int) -> list[Upload]:
        gpa = str(d.gpa).split(" ")[0]
        return [
            scan_upload(slot, "certificate.pdf", [degree_cert(p, d)], seed, f"{d.level}_CERT"),
            scan_upload(f"{slot}_Tanscript_", "transcript.pdf", transcript(p, d, 1, cgpa, gpa),
                        seed + 1, f"{d.level}_TRANSCRIPT"),
        ]  # fmt: skip

    up = [Upload(None, "civil_id.jpg", jpeg_bytes(card), "jpeg", [seg("NATIONAL_ID")], [front])]
    if n == 15:  # a class and no number: the certificate and the decision are enough
        cert = scan_upload("Bachelor", "certificate.pdf", [degree_cert(p, b)], s + 2,
                           "BACHELOR_CERT")  # fmt: skip
        decision = equivalency(p, b, "EQ/2024/8810", "20/11/2024", None)
        up += [cert, scan_upload(None, "equivalency.pdf", [decision], s + 3, "EQUIVALENCY")]
        facts.update(bachelor_country="GB", bachelor_award_date=b.award_date, has_equivalency=True)
        return up, ["uk_class_without_a_number"], facts
    if n in (16, 17):
        four = "3.28" if n == 16 else "2.80"
        cert = scan_upload("Bachelor", "certificate.pdf", [degree_cert(p, b)], s + 2,
                           "BACHELOR_CERT")  # fmt: skip
        marks = transcript(p, b, 1, "Cumulative Average", str(b.gpa), None, four, n == 17)
        report = toefl_report(p, ("23", "24", "22", "23", "92"), "18/01/2025")
        up += [
            cert,
            scan_upload("Bachelor_Tanscript_", "transcript.pdf", marks, s + 3,
                        "BACHELOR_TRANSCRIPT"),
            scan_upload("IELTS", "TOEFL.pdf", [report], s + 4, "TOEFL_REPORT"),
        ]  # fmt: skip
        facts.update(bachelor_gpa=f"{four}/4.00", toefl_total=92)
        return up, ["percentage_and_gpa_out_of_4"], facts
    up += papers(b, "Bachelor", s + 2)
    if n == 10:
        trf = ielts_trf(p, ("6.0", "6.5", "5.5", "6.0", "6.0"), True, "25XX900110SALH001A",
                        "15/03/2025")  # fmt: skip
        up.append(scan_upload("IELTS", "IELTS.pdf", [trf], s + 4, "IELTS_TRF"))
        facts.update(bachelor_gpa="3.50/4.00", ielts_overall=6.0, ielts_ukvi=True)
        return up, ["ukvi_ielts_below_6_5"], facts
    if n == 11:
        report = toefl_report(p, ("24", "25", "22", "24", "95"), "08/02/2025")
        up.append(scan_upload("IELTS", "TOEFL.pdf", [report], s + 4, "TOEFL_REPORT"))
        facts.update(bachelor_gpa="3.30/4.00", toefl_total=95, has_equivalency=False)
        return up, ["toefl_report", "foreign_bachelor_without_equivalency"], facts
    if n == 12:
        decision = equivalency(p, b, "EQ/2022/5120", "11/10/2022", "Very Good")
        trf = ielts_trf(p, ("7.0", "7.5", "6.5", "7.0", "7.0"), True, "22XX900112LAIF001A",
                        "11/06/2022")  # fmt: skip
        up.append(scan_upload(None, "equivalency.pdf", [decision], s + 4, "EQUIVALENCY"))
        up.append(scan_upload("IELTS", "IELTS.pdf", [trf], s + 5, "IELTS_TRF"))
        facts.update(bachelor_gpa="3.40/4.00", ielts_overall=7.0, ielts_ukvi=True,
                     bachelor_country="GB", bachelor_award_date=b.award_date,
                     has_equivalency=True)  # fmt: skip
        return up, ["uk_graduate_too_early", "ielts_older_than_two_years"], facts
    up += papers(p.degrees[1], "Master", s + 4)
    if n == 14:
        decision = equivalency(p, p.degrees[1], "EQ/2017/3307", "18/10/2017", None)
        report = pte_report(p, ("60", "63", "61", "64", "62"), "17/04/2025")
        up.append(scan_upload(None, "equivalency.pdf", [decision], s + 6, "EQUIVALENCY"))
        up.append(scan_upload("IELTS", "PTE.pdf", [report], s + 7, "OTHER_CERT"))
        facts.update(bachelor_gpa="78%", master_gpa="82%", pte_overall=62, has_equivalency=True)
        return up, ["australian_and_canadian_percentages", "pte_report"], facts
    trf = ielts_trf(p, ("7.0", "7.5", "6.5", "7.0", "7.0"), False, "25XX900113BADH001A",
                    "22/02/2025")  # fmt: skip
    up.append(scan_upload("IELTS", "IELTS.pdf", [trf], s + 6, "IELTS_TRF"))
    facts.update(bachelor_gpa="3.20/4.00", master_gpa="3.45/4.00", ielts_overall=7.0,
                 age_on_2025_08_28=40)  # fmt: skip
    return up, ["age_exactly_40_on_closing_date"], facts


def page_label(number: int, page: Page) -> dict[str, Any]:
    label: dict[str, Any] = {
        "page": number,
        "page_type": page.page_type,
        "values": page.values,
    }
    if page.also_printed:
        label["also_printed"] = page.also_printed
    if page.traps:
        label["traps"] = page.traps
    return label


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def file_name(p: Person, idx: int, u: Upload) -> str:
    if u.raw_name is not None:
        return u.raw_name
    upload_uuid = uuid.uuid5(UUID_NAMESPACE, f"{p.app_no}/{idx}")
    return f"{p.app_no}_{u.slot or ''}{upload_uuid}{u.original}"


def write_register(path: Path, ps: list[Person]) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Sheet1"
    cols = ["Sno", "Candidate Name", "ID", "Country", "English", "JobCode", "Specialization",
            "JobType", "Program Code"]  # fmt: skip
    ws.append(cols)
    numbered = {register_sno(p): p for p in ps}
    for i in range(1, max(numbered) + 1):
        if i == UNREGISTERED_ROW["Sno"]:
            ws.append([UNREGISTERED_ROW[c] for c in cols])
            continue
        p = numbered[i]
        ws.append([i, p.register_name, p.register_id or p.civil_id, "Oman", p.english_claim,
                   p.job_code, p.specialization, p.job_type, p.route])  # fmt: skip
    fixed = datetime(2025, 9, 1)
    wb.properties.created = fixed
    wb.properties.modified = fixed
    wb.properties.creator = "autoscreen-fixtures"
    wb.save(path)


def generate(out: Path) -> None:
    root = out / "applicants"
    if root.exists():
        shutil.rmtree(root)  # never leave stale files from an earlier generation
    ps = people()
    labels: dict[str, Any] = {
        "note": "Synthetic ground truth. All names, numbers and institutions are invented.",
        "register_rows_without_folder": [UNREGISTERED_ROW["Sno"]],
        "skipped_files": ["LECTURER_PREP/~$announcement.docx"],
        "applicants": [],
    }
    for p in ps:
        n = register_sno(p)
        folder = root / p.route / p.folder
        folder.mkdir(parents=True, exist_ok=True)
        ups, tags, facts = uploads_for(p, n)
        files = []
        for idx, u in enumerate(ups):
            name = file_name(p, idx, u)
            (folder / name).write_bytes(u.data)
            entry: dict[str, Any] = {
                "file": name,
                "slot": u.slot,
                "original_name": u.original if u.raw_name is None else None,
                "real_format": u.real_format,
                "text_layer": u.text_layer,
                "segments": u.segments,
                "pages": [page_label(i, pg) for i, pg in enumerate(u.pages, start=1)],
            }
            if u.scenarios:
                entry["scenarios"] = u.scenarios
            if u.flags:
                entry["flags"] = u.flags
            if u.note:
                entry["note"] = u.note
            files.append(entry)
        labels["applicants"].append(
            {
                "application_number": p.app_no,
                "route": p.route,
                "folder": p.folder,
                "register_sno": n,
                "register_name": p.register_name,
                "job_type": p.job_type,
                "scenarios": tags,
                "facts": facts,
                "files": files,
            }
        )
    # Office lock file in a route folder: not an applicant document; must be skipped.
    (root / "LECTURER_PREP" / "~$announcement.docx").write_bytes(b"\x0bsynthetic lock file\x00")
    write_register(out / "applicants.xlsx", ps)
    with (out / "labels.yaml").open("w", encoding="utf-8") as fh:
        # default_flow_style and aliases off: every page is spelled out, so it can be read alone
        dumper = yaml.SafeDumper
        dumper.ignore_aliases = lambda self, data: True  # type: ignore[method-assign]
        yaml.dump(labels, fh, dumper, allow_unicode=True, sort_keys=False, width=100)


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    generate(out)
    print(f"fixtures written to {out}")


if __name__ == "__main__":
    main()
