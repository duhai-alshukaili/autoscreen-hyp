"""Page classification with the real lexicon on hand-written texts (no OCR needed)."""

import pytest

from autoscreen.classify.lexicon import load_lexicon
from autoscreen.classify.pipeline import classify_page
from autoscreen.classify.signals import CompiledLexicon
from autoscreen.models import DocType, PageText, SourceFile, TextSource
from autoscreen.normalize.digits import normalize_page_text
from autoscreen.settings import Settings
from tests.conftest import REPO_ROOT


@pytest.fixture(scope="module")
def clex(settings: Settings) -> CompiledLexicon:
    return CompiledLexicon(load_lexicon(REPO_ROOT / "config/lexicons/doc_types.yaml"),
                           settings.classify)  # fmt: skip


def page(text: str, size: tuple[int, int] | None = (2480, 3508), conf: float = 90.0) -> PageText:
    return PageText(
        file_id="F1",
        page=1,
        source=TextSource.OCR,
        raw_text=text,
        norm_text=normalize_page_text(text),
        mean_conf=conf if text.strip() else None,
        image_size=size,
    )


def sf(fmt: str = "pdf", slot: str | None = None, name: str = "scan.pdf") -> SourceFile:
    return SourceFile(file_id="F1", applicant_folder="A", rel_path="R/A/x", sha256="0" * 64,
                      size=1, ext=fmt, real_format=fmt, slot_label=slot,
                      original_name=name)  # fmt: skip


def kind(clex: CompiledLexicon, text: str, **kw: object) -> DocType:
    size = kw.pop("size", (2480, 3508))
    return classify_page(page(text, size=size), sf(**kw), clex).doc_type  # type: ignore[arg-type]


def test_letterhead_only_page_is_unknown(clex: CompiledLexicon) -> None:
    assert kind(clex, "Sultanate of Oman\nسلطنة عمان\n") == DocType.UNKNOWN


def test_blank_scan_in_pdf_is_unknown_not_photo(clex: CompiledLexicon) -> None:
    assert kind(clex, "") == DocType.UNKNOWN


def test_blank_image_file_is_photo(clex: CompiledLexicon) -> None:
    assert kind(clex, "", fmt="jpeg", size=(413, 531)) == DocType.PHOTO


def test_slot_and_file_name_alone_cannot_type_a_page(clex: CompiledLexicon) -> None:
    assert kind(clex, "", slot="Bachelor", name="bachelor_certificate.pdf") == DocType.UNKNOWN


def test_cv_mentioning_three_degrees_is_cv(clex: CompiledLexicon) -> None:
    text = """Curriculum Vitae
    Education
    Bachelor of Science in Chemistry (2002)
    Master of Science in Chemistry (2008)
    Doctor of Philosophy in Analytical Chemistry (2016)
    Experience
    Skills
    """
    assert kind(clex, text) == DocType.CV


def test_master_equivalency_is_equivalency(clex: CompiledLexicon) -> None:
    text = """Ministry of Higher Education, Research and Innovation
    Equivalency Decision
    Qualification: Master of Science in Physics
    The above qualification is equated to: Master's degree."""
    assert kind(clex, text) == DocType.EQUIVALENCY


def test_master_transcript_is_not_bachelor(clex: CompiledLexicon) -> None:
    text = """Academic Transcript - Postgraduate Academic Record
    Programme: Master of Science in Physics
    Course Code Course Title Credit Hours Grade
    PHY501 Quantum Mechanics 3 A
    PHY502 Statistical Physics 3 B+
    PHY503 Electrodynamics 3 A
    PHY504 Research Methods 3 A-
    Cumulative GPA (CGPA): 3.50"""
    assert kind(clex, text) == DocType.MASTER_TRANSCRIPT


def test_arabic_transcript(clex: CompiledLexicon) -> None:
    text = """كشف الدرجات
    برنامج البكالوريوس في الكيمياء
    الساعات المعتمدة
    المعدل التراكمي: ٣٫١٠"""
    assert kind(clex, text) == DocType.BACHELOR_TRANSCRIPT


def test_arabic_graduation_letter(clex: CompiledLexicon) -> None:
    text = """إلى من يهمه الأمر
    إفادة تخرج
    تفيد الكلية بأن الطالب أنهى متطلبات درجة البكالوريوس"""
    assert kind(clex, text) == DocType.GRADUATION_LETTER


def test_experience_letter(clex: CompiledLexicon) -> None:
    text = """To Whom It May Concern
    Experience Certificate
    This is to certify that the bearer has been working with us as a laboratory technician."""
    assert kind(clex, text) == DocType.EXPERIENCE_LETTER


def test_toefl(clex: CompiledLexicon) -> None:
    text = "TOEFL iBT Test Taker Score Report\nETS\nTotal Score 95\nReading 24 Listening 25"
    assert kind(clex, text) == DocType.TOEFL_REPORT


def test_ocr_noise_tolerated(clex: CompiledLexicon) -> None:
    # one wrong letter in each long cue
    text = "IELTS\nTest Rcport Form\nOverall Band Scorc\nListening Reading Writing Speaking"
    pc = classify_page(page(text), sf(), clex)
    assert pc.doc_type == DocType.IELTS_TRF
    fired = {e.entry_id: e.matched_text for e in pc.evidence}
    assert fired["LEX-IELTS-02"] == "test rcport form"
    assert fired["LEX-IELTS-03"] == "overall band scorc"


def test_evidence_names_entries_and_spans(clex: CompiledLexicon) -> None:
    pc = classify_page(page("IDENTITY CARD\nCivil Number: 12345678", size=(1019, 648)), sf(), clex)
    assert pc.doc_type == DocType.NATIONAL_ID
    ids = {(e.entry_id, e.matched_text) for e in pc.evidence}
    assert ("LEX-ID-01", "identity card") in ids
    assert ("LEX-ID-14", "civil number: 12345678") in ids
    assert ("LAY-CARD-01", "aspect 1.57") in ids


def test_evidence_is_deterministic(clex: CompiledLexicon) -> None:
    text = "Curriculum Vitae\nEducation\nExperience\nSkills\nBachelor of Arts"
    a = classify_page(page(text), sf(), clex)
    b = classify_page(page(text), sf(), clex)
    assert a == b
