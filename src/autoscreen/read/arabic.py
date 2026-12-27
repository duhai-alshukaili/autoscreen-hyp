"""Which pages take the Arabic route, and whether a transcription can be used.

Spec: docs/specs/01-first-reading.md, steps 1.3 and 1.4.
"""

from __future__ import annotations

import re
from collections.abc import Collection

from autoscreen.models import PageImage, PageType, PageValues

# Letters, Arabic-Indic and Persian digits, and presentation forms. Punctuation does not count.
_ARABIC = re.compile(
    "[\u0620-\u064a\u0660-\u0669\u066e-\u06d3\u06d5\u06ee-\u06fc\u06ff\u0750-\u077f"
    "\u08a0-\u08c9\ufb50-\ufbb1\ufbd3-\ufd3d\ufd50-\ufdfb\ufe70-\ufefc]"
)


def has_arabic(text: str) -> bool:
    return _ARABIC.search(text) is not None


def takes_arabic_route(
    page: PageImage, values: PageValues, trigger_fields: Collection[str]
) -> bool:
    if page.text_layer or values.doc_type is PageType.NATIONAL_ID:
        return False
    printed = (getattr(entry, name) for entry in values.degrees for name in trigger_fields)
    return any(value.raw is not None and has_arabic(value.raw) for value in printed)


def is_looping(text: str, repeats: int) -> bool:
    """Whether a phrase occurs ``repeats`` or more times in a row.

    A phrase must hold a letter: dotted lines and columns of numbers are normal on forms.
    """
    words = text.split()
    for length in range(1, len(words) // repeats + 1):
        run = 0  # words in a row that equal the one ``length`` places earlier
        for i in range(length, len(words)):
            run = run + 1 if words[i] == words[i - length] else 0
            if run >= length * (repeats - 1):
                phrase = words[i - length + 1 : i + 1]
                if any(c.isalpha() for word in phrase for c in word):
                    return True
    return False
