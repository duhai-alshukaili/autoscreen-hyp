from autoscreen.classify.textnorm import match_norm, tokens


def test_casefold_and_ligatures() -> None:
    assert match_norm("Microsoft Oﬃce PROFICIENCY") == "microsoft office proficiency"


def test_whitespace_collapsed_per_line_and_lines_kept() -> None:
    assert match_norm("  Curriculum   Vitae \n\n\t Education  ") == "curriculum vitae\neducation"


def test_arabic_letter_variants() -> None:
    # alef with hamza, ta marbuta, alef maqsura, tatweel, diacritics
    assert match_norm("إفادة") == match_norm("افاده")
    assert match_norm("مستـــوى") == "مستوي"
    assert match_norm("شَهَادَة") == "شهاده"
    assert match_norm("آداب") == "اداب"


def test_arabic_presentation_forms_folded() -> None:
    assert match_norm("\ufeb3\ufee0\ufec4\ufee8\ufe94") == match_norm("سلطنة")


def test_ascii_digits_from_arabic_indic() -> None:
    assert match_norm("\u200f٣٫٢٥") == "3\u066b25"  # separator left for Stage 2


def test_tokens() -> None:
    assert tokens("Test Report-Form: No.") == ["test", "report", "form", "no"]
