import pytest

from autoscreen.classify.match import PhraseMatcher
from autoscreen.classify.textnorm import match_norm


def m(phrase: str, lang: str = "en", min_len: int = 8, edits: int = 1) -> PhraseMatcher:
    return PhraseMatcher(phrase, lang, fuzzy_min_len=min_len, fuzzy_max_edits=edits)


def find(matcher: PhraseMatcher, text: str) -> str | None:
    hit = matcher.find(match_norm(text))
    return hit.text if hit else None


def test_case_insensitive_exact_phrase() -> None:
    assert find(m("Test Report Form"), "IELTS\nTEST REPORT FORM\n") == "test report form"


def test_phrase_may_span_a_line_break() -> None:
    assert find(m("Overall Band Score"), "Overall Band\nScore 7.0") == "overall band\nscore"


def test_word_boundaries() -> None:
    assert find(m("MBA"), "The Ambassador wrote") is None
    assert find(m("MBA"), "holder of an MBA.") == "mba"
    assert find(m("B.Sc"), "a B.Sc degree") == "b.sc"
    assert find(m("B.Sc"), "aB.Sc") is None


def test_fuzzy_needs_min_length() -> None:
    # 7 characters: exact only. 8 characters: one OCR error tolerated.
    assert find(m("diploma"), "dipl0ma") is None
    assert find(m("academic"), "acadernic") is None  # 2 edits ("rn" for "m")
    assert find(m("academic"), "acadenic") == "acadenic"
    assert find(m("academic", edits=0), "acadenic") is None


def test_fuzzy_exact_length_boundary() -> None:
    assert len(match_norm("transcr")) == 7
    assert find(m("transcr"), "transcx") is None
    assert len(match_norm("transcri")) == 8
    assert find(m("transcri"), "transcxi") == "transcxi"


def test_fuzzy_tolerates_merged_and_split_words() -> None:
    assert find(m("Course Code"), "= CourseCode | Course Title") == "coursecode"
    assert find(m("Credit Hours"), "Cred it Hours 3") == "cred it hours"


def test_fuzzy_prefers_exact_hit() -> None:
    hit = m("Transcript").find(match_norm("Transcrlpt and Transcript"))
    assert hit is not None and hit.text == "transcript" and not hit.fuzzy


def test_arabic_with_clitic_prefix() -> None:
    assert find(m("بكالوريوس", "ar"), "شهادة البكالوريوس") == "البكالوريوس"
    assert find(m("بكالوريوس", "ar"), "وبالبكالوريوس") is None  # prefix chain too long
    assert find(m("معادلة", "ar"), "قرار معادلة مؤهل") == "معادله"
    # every word of an Arabic phrase may carry its own article or clitic
    assert find(m("بطاقة شخصية", "ar"), "البطاقة الشخصية") == "البطاقه الشخصيه"
    assert find(m("بكالوريوس", "ar"), "للبكالوريوس") == "للبكالوريوس"
    assert find(m("البطاقة الشخصية", "ar"), "IDENTITY CARD البطاقة الشخصية") == "البطاقه الشخصيه"


def test_arabic_prefix_only_for_arabic_entries() -> None:
    assert find(m("card", "en"), "lcard") is None


def test_empty_phrase_rejected() -> None:
    with pytest.raises(ValueError):
        m("  ")
