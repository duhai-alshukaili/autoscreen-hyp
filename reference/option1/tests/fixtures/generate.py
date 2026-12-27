"""Generate the synthetic applicant fixtures.

Usage:  uv run python tests/fixtures/generate.py [OUT_DIR]

Writes, under OUT_DIR (default: this folder):
  applicants/<ROUTE>/<Applicant Name>/<files>   fake uploads, named like the portal names them
  applicants.xlsx                               fake applicant register
  labels.yaml                                   ground truth: expected types, flags and facts

Every name, number and institution here is invented. Every page carries a SPECIMEN footer.
Output is deterministic: PDFs have fixed metadata and no random ID, upload UUIDs are uuid5 of
a fixed namespace, and scan noise comes from a seeded generator. (The xlsx embeds zip
timestamps, so compare it by cell values, not bytes.)

Arabic text needs the Noto Sans Arabic font; set AUTOSCREEN_FIXTURE_FONT_DIR if it is not in
/usr/share/fonts/truetype/noto.
"""

from __future__ import annotations

import io
import os
import random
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
from PIL import Image, ImageDraw, ImageFilter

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
"""

# ---------------------------------------------------------------------------
# Rendering primitives
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Page:
    html: str
    size: tuple[float, float] = A4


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


def scan_effect(img: Image.Image, seed: int, angle: float) -> Image.Image:
    """Grayscale, slight tilt, blur and seeded specks: looks like a flatbed scan."""
    rng = random.Random(seed)
    g = img.convert("L").rotate(
        angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255
    )
    draw = ImageDraw.Draw(g)
    w, h = g.size
    for _ in range(w * h // 4000):
        x, y = rng.randrange(w), rng.randrange(h)
        draw.point((x, y), fill=rng.randrange(60, 200))
    return g.filter(ImageFilter.GaussianBlur(0.6))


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


def scanned_pdf(pages: list[Page], seed: int, dpi: int = 150) -> bytes:
    """Image-only PDF (no text layer), one scanned image per page."""
    doc = pymupdf.open()
    for i, img in enumerate(rasterize(pages, dpi)):
        angle = [0.8, -0.6, 1.2, -1.0][(seed + i) % 4]
        scan = scan_effect(img, seed * 100 + i, angle)
        # Page.insert_image names the image XObject from the clock and a random number; MuPDF's
        # own image-to-PDF conversion uses stable names. JPEG DPI metadata sets the page size.
        buf = io.BytesIO()
        scan.save(buf, format="JPEG", quality=70, dpi=(dpi, dpi))
        with pymupdf.open("jpeg", buf.getvalue()) as img_doc:
            page_pdf = pymupdf.open("pdf", img_doc.convert_to_pdf())
        doc.insert_pdf(page_pdf)
    return pdf_bytes(doc)


def scanned_image(page: Page, seed: int, dpi: int = 200) -> Image.Image:
    return scan_effect(rasterize([page], dpi)[0], seed, 0.5)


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


NORTHBAY = "Northbay College of Applied Sciences"
WEXMOOR = "Wexmoor University"
KINABALU = "Kinabalu Metropolitan University"
EMPLOYER = "University of Technology and Applied Sciences, Rustaq"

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
<p>Nationality: OMANI &nbsp; Expiry Date: 14/02/2029</p>
</div>"""
    return Page(html, ID_CARD)


def cv_page(p: Person, employed: bool) -> Page:
    edu = "".join(
        f"<li>{d.title} in {d.major}, {d.institution}, {d.country_name} ({d.award_date[:4]})"
        f"{', GPA ' + d.gpa if d.gpa else ''}</li>"
        for d in p.degrees
    )
    exp = (
        f"<li>Laboratory Technician, {EMPLOYER} (2019 &ndash; present). Supports teaching "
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
    return Page(html)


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
    return Page(html)


def arabic_bachelor_cert(p: Person) -> Page:
    html = f"""
<p class="arc"><b>سلطنة عمان</b></p>
<p class="arc"><b>كلية نورثباي للعلوم التطبيقية</b></p>
<br/>
<p class="arc" style="font-size:20pt"><b>شهادة البكالوريوس</b></p>
<br/>
<p class="ar">تشهد كلية نورثباي للعلوم التطبيقية بأن الطالبة: <b>{p.name_ar}</b></p>
<p class="ar">قد أتمت بنجاح جميع متطلبات الحصول على درجة البكالوريوس في تخصص تقنية المعلومات</p>
<p class="ar">بتقدير جيد جداً والمعدل التراكمي ٣٫٢٥ من ٤٫٠٠</p>
<p class="ar">تاريخ التخرج: ١٥/٠٦/٢٠١٨</p>
<br/><br/>
<p class="ar">عميد الكلية</p>
"""
    return Page(html)


def transcript(p: Person, d: Degree, n_pages: int, final_line: str) -> list[Page]:
    level_word = {"BACHELOR": "Undergraduate", "MASTER": "Postgraduate", "PHD": "Doctoral"}[d.level]
    rows_per_page = len(COURSES) // n_pages
    pages = []
    for pi in range(n_pages):
        rows = ""
        for ci in range(pi * rows_per_page, (pi + 1) * rows_per_page):
            title = COURSES[ci].format(m=d.major)
            code = f"{d.code_prefix}{100 + ci * 7}"
            rows += f"<tr><td>{code}</td><td>{title}</td><td>3</td><td>{GRADES[ci % 10]}</td></tr>"
        last = pi == n_pages - 1
        tail = (
            f"<p><b>{final_line}</b></p><p>Total Credit Hours Earned: {len(COURSES) * 3}</p>"
            f"<p>Degree: {d.title} in {d.major} &nbsp; Graduation Date: {d.award_date_text}</p>"
            if last
            else f"<p>Term Credits: {rows_per_page * 3} &nbsp; continued on next page</p>"
        )
        html = f"""
<h1>{d.institution}</h1>
<h2>Academic Transcript &ndash; {level_word} Academic Record</h2>
<p>Student Name: {p.register_name} &nbsp; Student ID: S{p.app_no}</p>
<p>Programme: {d.title} in {d.major} &nbsp; Page {pi + 1} of {n_pages}</p>
<table><tr><th>Course Code</th><th>Course Title</th><th>Credit Hours</th><th>Grade</th></tr>
{rows}</table>
{tail}
"""
        pages.append(Page(html))
    return pages


def equivalency(p: Person, d: Degree, ref: str, date_text: str, grade: str) -> Page:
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
<p>The above qualification is equated to: <b>{d.level.title()}'s degree</b>
in {d.major}. Equivalent grade: {grade}.</p>
<br/><p>Director of Recognition and Equivalency</p>
"""
    return Page(html)


def graduation_letter(p: Person, d: Degree) -> Page:
    html = f"""
<h1>{d.institution}</h1>
<p class="c">Office of Admissions and Registration</p>
<br/>
<p>Date: 02/08/2023</p>
<p><b>To Whom It May Concern</b></p>
<p>This is to certify that <b>{p.register_name}</b> (Student ID S{p.app_no}) has completed all
the requirements for the degree of <b>{d.title} in {d.major}</b>. The graduation date is
{d.award_date_text}, with a cumulative GPA of {d.gpa}. The official certificate will be
issued at the graduation ceremony.</p>
<p>This letter is issued at the request of the student.</p>
<br/><p>Registrar</p>
"""
    return Page(html)


def ielts_trf(
    p: Person, bands: tuple[str, str, str, str, str], ukvi: bool, trf: str, date_text: str
) -> Page:
    family, first = p.register_name.split(" ", 1)[1], p.register_name.split(" ", 1)[0]
    module = "ACADEMIC"
    ukvi_line = "<p class='c'><b>IELTS for UKVI</b></p>" if ukvi else ""
    lst, rd, wr, sp, ov = bands
    html = f"""
<h1>IELTS</h1>
<h2>Test Report Form</h2>
{ukvi_line}
<p class="c">{module}</p>
<p>Centre Number: XX901 &nbsp; Date: {date_text} &nbsp; Candidate Number: 00{p.app_no[-4:]}</p>
<p><b>Candidate Details</b></p>
<p>Family Name: {family.upper()}</p>
<p>First Name(s): {first.upper()}</p>
<p>Date of Birth: {p.dob_text} &nbsp; Sex (M/F): {p.sex}</p>
<p>Country or Region of Origin: OMAN</p>
<p><b>Test Results</b></p>
<table><tr><th>Listening</th><th>Reading</th><th>Writing</th><th>Speaking</th>
<th>Overall Band Score</th><th>CEFR Level</th></tr>
<tr><td>{lst}</td><td>{rd}</td><td>{wr}</td><td>{sp}</td><td><b>{ov}</b></td><td>B2</td></tr>
</table>
<br/>
<p>Test Report Form Number: {trf}</p>
<p class="small">Administrator Comments: none. Validation stamp: test centre XX901.</p>
"""
    return Page(html)


def icdl_cert(p: Person) -> Page:
    html = f"""
<h1>ICDL</h1>
<h2>Certificate of Achievement</h2>
<br/>
<p class="c">This is to certify that</p>
<h2>{p.register_name}</h2>
<p class="c">has successfully completed the ICDL Workforce modules:</p>
<p class="c">Computer Essentials &bull; Online Essentials &bull; Word Processing &bull;
Spreadsheets &bull; Presentation</p>
<p class="c">Training Centre: Northbay Skills Centre (invented) &nbsp; Date: 11/03/2022</p>
<p class="c">Certificate No.: ICDL-XX-{p.app_no}</p>
"""
    return Page(html)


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
    return [a1, a2, a3, a4, a5, a6, a7, a8]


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
    text_layer: bool = False
    flags: list[str] = field(default_factory=list)  # expected Stage 0/1 flags
    note: str = ""
    raw_name: str | None = None  # use as the whole file name (unparsable case)


def seg(doc_type: str, *pages: int) -> dict[str, Any]:
    return {"pages": list(pages) or [1], "doc_type": doc_type}


def uploads_for(p: Person, n: int) -> tuple[list[Upload], list[str], dict[str, Any]]:
    """Return (uploads, scenario tags, expected facts) for applicant number n (1-8)."""
    s = int(p.app_no)  # base seed
    b = p.degrees[0]
    facts: dict[str, Any] = {"dob": p.dob, "civil_id": p.civil_id, "nationality": "OM"}
    up: list[Upload] = []

    def id_jpg(orig: str = "civil_id.jpg") -> Upload:
        img = scanned_image(id_card(p), s + 1, dpi=300).convert("RGB")
        return Upload(None, orig, jpeg_bytes(img), "jpeg", [seg("NATIONAL_ID")])

    if n == 1:
        up = [
            id_jpg(),
            Upload(None, "CV.pdf", text_pdf([cv_page(p, False)]), "pdf", [seg("CV")], True),
            Upload("Bachelor", "Bachelor_Certificate.pdf", text_pdf([degree_cert(p, b)]), "pdf",
                   [seg("BACHELOR_CERT")], True),
            Upload("Bachelor_Tanscript_", "transcript.pdf",
                   scanned_pdf(transcript(p, b, 2, "Cumulative GPA (CGPA): 3.42"), s + 2), "pdf",
                   [seg("BACHELOR_TRANSCRIPT", 1, 2)]),
            Upload("IELTS", "IELTS.PDF",
                   scanned_pdf([ielts_trf(p, ("7.5", "7.0", "6.5", "6.5", "7.0"), True,
                                          "24XX900101HAMS001A", "18/01/2025")], s + 3),
                   "pdf", [seg("IELTS_TRF")]),
        ]  # fmt: skip
        tags = ["clean_case", "text_layer_pdf", "scanned_pdf", "double_space_folder",
                "uppercase_extension"]  # fmt: skip
        facts.update(bachelor_gpa="3.42/4.00", ielts_overall=7.0, ielts_ukvi=True)
    elif n == 2:
        idp = phone_photo(id_card(p), s + 1, dpi=300)
        cert = phone_photo(degree_cert(p, b), s + 2)
        up = [
            # EXIF orientation 6: stored pixels rotated 90 deg CCW; viewer rotates back.
            Upload(None, "ID.JPG", jpeg_bytes(idp.rotate(90, expand=True), 80, orientation=6),
                   "jpeg", [seg("NATIONAL_ID")], note="phone photo, EXIF orientation 6"),
            # Upside down with no EXIF tag: needs orientation detection (OSD).
            Upload("Bachelor", "certificate.jpg", jpeg_bytes(cert.rotate(180), 80), "jpeg",
                   [seg("BACHELOR_CERT")], note="phone photo, rotated 180, no EXIF"),
            Upload("Bachelor_Tanscript_", "transcript.pdf",
                   scanned_pdf(transcript(p, b, 2, "Cumulative GPA (CGPA): 2.85"), s + 3), "pdf",
                   [seg("BACHELOR_TRANSCRIPT", 1, 2)]),
            Upload("IELTS", "ICDL.pdf", scanned_pdf([icdl_cert(p)], s + 4), "pdf",
                   [seg("OTHER_CERT")], flags=["misfiled"],
                   note="ICDL certificate uploaded in the IELTS slot"),
            Upload(None, "cv.pdf", scanned_pdf([cv_page(p, False)], s + 5), "pdf", [seg("CV")]),
        ]  # fmt: skip
        tags = ["rotated_phone_photo", "exif_orientation", "misfiled_icdl_in_ielts_slot",
                "no_english_proof", "register_id_mismatch"]  # fmt: skip
        facts.update(bachelor_gpa="2.85/4.00", register_id="99000120")
    elif n == 3:
        cert = scanned_image(arabic_bachelor_cert(p), s + 1)
        up = [
            id_jpg("بطاقة.jpg"),
            Upload("Bachelor", "شهادة_البكالوريوس.png", png_bytes(cert), "png",
                   [seg("BACHELOR_CERT")], note="Arabic certificate, Arabic-Indic digits"),
            Upload("Bachelor_Tanscript_", "transcript.pdf",
                   scanned_pdf(transcript(p, b, 2, "Cumulative GPA (CGPA): 3.25"), s + 2), "pdf",
                   [seg("BACHELOR_TRANSCRIPT", 1, 2)]),
            Upload("IELTS", "ielts_ukvi.pdf",
                   scanned_pdf([ielts_trf(p, ("6.5", "6.5", "6.0", "7.0", "6.5"), True,
                                          "24XX900103AISK001A", "05/03/2025")], s + 3),
                   "pdf", [seg("IELTS_TRF")]),
        ]  # fmt: skip
        tags = ["arabic_certificate", "arabic_file_name", "age_boundary_exactly_30",
                "ielts_boundary_6_5"]  # fmt: skip
        facts.update(bachelor_gpa="3.25/4.00", ielts_overall=6.5, ielts_ukvi=True,
                     age_on_2025_08_31=30)  # fmt: skip
    elif n == 4:
        combined = [
            equivalency(p, b, "EQ/2024/7731", "03/10/2024", "Excellent"),
            *transcript(p, b, 2, "Final Weighted Average: 72% (First Class Honours)"),
        ]
        id_png = scanned_image(id_card(p), s + 1, dpi=300)
        up = [
            Upload(None, "id_card.png", png_bytes(id_png), "png", [seg("NATIONAL_ID")]),
            Upload("Bachelor", "BEng_certificate.pdf", text_pdf([degree_cert(p, b)]), "pdf",
                   [seg("BACHELOR_CERT")], True),
            Upload("Bachelor_Tanscript_", "equivalency_and_transcript.pdf",
                   scanned_pdf(combined, s + 2), "pdf",
                   [seg("EQUIVALENCY", 1), seg("BACHELOR_TRANSCRIPT", 2, 3)],
                   flags=["multi_document_file"]),
            Upload(None, "CV.pdf", text_pdf([cv_page(p, False)]), "pdf", [seg("CV")], True),
        ]  # fmt: skip
        tags = ["combined_equivalency_and_transcript", "uk_graduate_english_exempt",
                "uk_class_no_gpa"]  # fmt: skip
        facts.update(bachelor_country="GB", bachelor_award_date=b.award_date,
                     bachelor_gpa=None, has_equivalency=True)  # fmt: skip
    elif n == 5:
        letter = scanned_pdf([graduation_letter(p, b)], s + 1)
        up = [
            id_jpg(),
            Upload("Bachelor", "graduation_letter.pdf", letter, "pdf", [seg("GRADUATION_LETTER")]),
            Upload("Bachelor_Tanscript_", "graduation_letter.pdf", letter, "pdf",
                   [seg("GRADUATION_LETTER")], flags=["duplicate", "misfiled"],
                   note="same bytes as the Bachelor slot upload; a letter in the transcript slot"),
            Upload("IELTS", "IELTS_result.pdf",
                   scanned_pdf([ielts_trf(p, ("6.5", "6.5", "6.0", "6.5", "6.5"), False,
                                          "24XX900105SHAM001A", "20/11/2024")], s + 2),
                   "pdf", [seg("IELTS_TRF")]),
        ]  # fmt: skip
        tags = ["duplicate_upload", "missing_bachelor_transcript", "ielts_not_ukvi"]
        facts.update(bachelor_gpa="3.10/4.00", ielts_overall=6.5, ielts_ukvi=False)
    elif n == 6:
        m = p.degrees[1]
        up = [
            id_jpg(),
            Upload(None, "CV.pdf", text_pdf([cv_page(p, True)]), "pdf", [seg("CV")], True),
            Upload("Bachelor", "bachelor.pdf", scanned_pdf([degree_cert(p, b)], s + 1), "pdf",
                   [seg("BACHELOR_CERT")]),
            Upload("Bachelor_Tanscript_", "bachelor_transcript.pdf",
                   scanned_pdf(transcript(p, b, 2, "Cumulative Average: 82%"), s + 2), "pdf",
                   [seg("BACHELOR_TRANSCRIPT", 1, 2)]),
            Upload("Master", "master.pdf", text_pdf([degree_cert(p, m)]), "pdf",
                   [seg("MASTER_CERT")], True),
            Upload("Master_Tanscript_", "master_transcript.pdf",
                   scanned_pdf(transcript(p, m, 1, "Cumulative GPA (CGPA): 3.00"), s + 3), "pdf",
                   [seg("MASTER_TRANSCRIPT")]),
            Upload(None, "equivalency_master.pdf",
                   scanned_pdf([equivalency(p, m, "EQ/2014/2210", "12/06/2014", "Good")], s + 4),
                   "pdf", [seg("EQUIVALENCY")]),
            Upload("IELTS", "IELTS.pdf",
                   scanned_pdf([ielts_trf(p, ("6.0", "6.0", "5.5", "6.5", "6.0"), False,
                                          "25XX900106KHAS001A", "09/02/2025")], s + 5),
                   "pdf", [seg("IELTS_TRF")]),
        ]  # fmt: skip
        tags = ["percentage_gpa_no_conversion", "gpa_boundary_3_00", "ielts_boundary_6_0",
                "age_one_day_short_of_40", "foreign_master_with_equivalency"]  # fmt: skip
        facts.update(bachelor_gpa="82%", master_gpa="3.00/4.00", ielts_overall=6.0,
                     age_on_2025_08_28=39)  # fmt: skip
    elif n == 7:
        m, d = p.degrees[1], p.degrees[2]
        id_png = scanned_image(id_card(p), s + 1, dpi=300)
        up = [
            Upload(None, "civil_id.jpg", png_bytes(id_png), "png", [seg("NATIONAL_ID")],
                   flags=["format_mismatch"], note="PNG bytes with a .jpg extension"),
            Upload(None, "CV.pdf", text_pdf([cv_page(p, True)]), "pdf", [seg("CV")], True),
            Upload("Bachelor", "bsc.pdf", scanned_pdf([degree_cert(p, b)], s + 2), "pdf",
                   [seg("BACHELOR_CERT")]),
            Upload("Bachelor_Tanscript_", "bsc_transcript.pdf",
                   scanned_pdf(transcript(p, b, 2, "Cumulative GPA (CGPA): 3.60"), s + 3), "pdf",
                   [seg("BACHELOR_TRANSCRIPT", 1, 2)]),
            Upload("Master", "msc.pdf", scanned_pdf([degree_cert(p, m)], s + 4), "pdf",
                   [seg("MASTER_CERT")]),
            Upload("Master_Tanscript_", "msc_transcript.pdf",
                   scanned_pdf(transcript(p, m, 1, "Cumulative GPA (CGPA): 3.70"), s + 5), "pdf",
                   [seg("MASTER_TRANSCRIPT")]),
            Upload(None, "PhD_certificate.pdf", text_pdf([degree_cert(p, d)]), "pdf",
                   [seg("PHD_CERT")], True),
            Upload(None, "equivalency_phd.pdf",
                   scanned_pdf([equivalency(p, d, "EQ/2017/0458", "07/05/2017", "Not stated")],
                               s + 6), "pdf", [seg("EQUIVALENCY")]),
            Upload("IELTS", "IELTS.pdf",
                   scanned_pdf([ielts_trf(p, ("6.5", "7.0", "6.0", "6.5", "6.5"), False,
                                          "25XX900107MOHG001A", "14/04/2025")], s + 7),
                   "pdf", [seg("IELTS_TRF")]),
        ]  # fmt: skip
        tags = ["folder_name_transliteration_variant", "extension_format_mismatch",
                "three_degrees", "no_phd_transcript"]  # fmt: skip
        facts.update(ielts_overall=6.5, phd_country="GB")
    else:
        m = p.degrees[1]
        good_master = text_pdf([degree_cert(p, m)])
        up = [
            id_jpg(),
            Upload(None, "photo.jpg", jpeg_bytes(portrait_photo(), 85), "jpeg", [seg("PHOTO")]),
            Upload("Bachelor", "BA.pdf", scanned_pdf([degree_cert(p, b)], s + 1), "pdf",
                   [seg("BACHELOR_CERT")]),
            Upload("Bachelor_Tanscript_", "BA_transcript.pdf",
                   scanned_pdf(transcript(p, b, 2, "Cumulative GPA (CGPA): 3.30"), s + 2), "pdf",
                   [seg("BACHELOR_TRANSCRIPT", 1, 2)]),
            Upload("Master", "MA_certificate.pdf", good_master[: len(good_master) // 3], "pdf",
                   [seg("UNREADABLE")], flags=["unreadable"], note="truncated, corrupt PDF"),
            Upload("Master_Tanscript_", "MA_transcript.pdf",
                   scanned_pdf(transcript(p, m, 1, "Cumulative GPA (CGPA): 3.50"), s + 3), "pdf",
                   [seg("MASTER_TRANSCRIPT")]),
            Upload(None, "", scanned_pdf([cv_page(p, True)], s + 4), "pdf", [seg("CV")],
                   flags=["filename_unparsed"], raw_name="scan 2.pdf"),
            Upload("IELTS", "IELTS.pdf",
                   scanned_pdf([ielts_trf(p, ("6.5", "6.5", "6.5", "7.0", "6.5"), False,
                                          "25XX900108HUDR001A", "02/06/2025")], s + 5),
                   "pdf", [seg("IELTS_TRF")]),
        ]  # fmt: skip
        tags = ["english_related_below_7", "photo_only_page", "corrupt_pdf",
                "unparsable_file_name"]  # fmt: skip
        facts.update(ielts_overall=6.5, bachelor_gpa="3.30/4.00", master_gpa="3.50/4.00")
    return up, tags, facts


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
    for i, p in enumerate(ps, start=1):
        ws.append([i, p.register_name, p.register_id or p.civil_id, "Oman", p.english_claim,
                   p.job_code, p.specialization, p.job_type, p.route])  # fmt: skip
    ws.append([UNREGISTERED_ROW[c] for c in cols])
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
    for n, p in enumerate(ps, start=1):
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
            }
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
        yaml.safe_dump(labels, fh, allow_unicode=True, sort_keys=False, width=100)


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    generate(out)
    print(f"fixtures written to {out}")


if __name__ == "__main__":
    main()
