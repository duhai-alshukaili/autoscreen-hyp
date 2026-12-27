from autoscreen.normalize.digits import normalize_page_text, to_ascii_digits


def test_arabic_indic_digits() -> None:
    assert to_ascii_digits("٠١٢٣٤٥٦٧٨٩") == "0123456789"


def test_persian_digits() -> None:
    assert to_ascii_digits("۰۱۲۳۴۵۶۷۸۹") == "0123456789"


def test_other_text_unchanged() -> None:
    assert to_ascii_digits("تاريخ ١٥/٠٦/٢٠١٨ GPA 3.42") == "تاريخ 15/06/2018 GPA 3.42"


def test_arabic_decimal_separator_left_for_stage_2() -> None:
    assert to_ascii_digits("٣٫٢٥") == "3٫25"


def test_normalize_page_text_strips_bidi_marks() -> None:
    assert normalize_page_text("\u200e١٥/٠٦\u200f \u061cx") == "15/06 x"
