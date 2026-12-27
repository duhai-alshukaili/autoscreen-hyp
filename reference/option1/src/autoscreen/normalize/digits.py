"""Digit normalization shared by Stage 0 (normalized page text) and Stage 2."""

from __future__ import annotations

_DIGITS = {
    **{0x0660 + i: str(i) for i in range(10)},  # Arabic-Indic ٠-٩
    **{0x06F0 + i: str(i) for i in range(10)},  # Extended Arabic-Indic (Persian) ۰-۹
}
# Invisible bidirectional marks that OCR emits around numbers in Arabic text:
# LRM, RLM, ALM, and the embedding/isolate controls.
_BIDI_MARKS = {
    cp: None
    for cp in (0x200E, 0x200F, 0x061C, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E)
    + tuple(range(0x2066, 0x206A))
}


def to_ascii_digits(text: str) -> str:
    """Convert Arabic-Indic and Persian digits to ASCII. Nothing else changes.

    The Arabic decimal separator (U+066B) is deliberately left alone: whether it is a decimal
    point is a field-level decision for Stage 2.
    """
    return text.translate(_DIGITS)


def normalize_page_text(text: str) -> str:
    """The normalized copy of page text: ASCII digits, no invisible bidi marks."""
    return to_ascii_digits(text).translate(_BIDI_MARKS)
