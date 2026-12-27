import json

import pytest

from autoscreen.models import PageImage, PageValues, PngPaths
from autoscreen.read.arabic import has_arabic, is_looping, takes_arabic_route
from tests.unit.page_values import degree, page_values

TRIGGERS = ("degree_title", "major", "institution", "award_date")


def _page(text_layer: str = "") -> PageImage:
    return PageImage(
        file_id="F1",
        page=1,
        png_paths=PngPaths(reader="r.png", transcriber="t.png"),
        image_size=(10, 10),
        source_size=(10, 10),
        text_layer=text_layer,
    )


def _values(**changes: object) -> PageValues:
    return PageValues.model_validate_json(json.dumps(page_values(**changes)))


@pytest.mark.parametrize(
    ("text", "want"),
    [("نظم", True), ("٢٠١٨", True), ("2018", False), ("Zürich", False), ("", False), ("،", False)],
)
def test_has_arabic(text: str, want: bool) -> None:
    assert has_arabic(text) is want


def test_arabic_major_takes_the_route_in_any_entry() -> None:
    values = _values(degrees=[degree(major="Physics"), degree(major="تقنية المعلومات")])
    assert takes_arabic_route(_page(), values, TRIGGERS)


def test_only_trigger_fields_and_only_printed_values_count() -> None:
    assert not takes_arabic_route(
        _page(), _values(degrees=[degree(classification="جيد")]), TRIGGERS
    )
    labelled = degree()
    labelled["major"] = {"raw": "Physics", "label": "التخصص"}
    assert not takes_arabic_route(_page(), _values(degrees=[labelled]), TRIGGERS)


def test_a_null_value_does_not_trigger_it() -> None:
    entry = degree()
    entry["major"] = {"raw": None, "label": "التخصص"}
    assert not takes_arabic_route(_page(), _values(degrees=[entry]), TRIGGERS)


def test_id_card_and_text_layer_page_do_not_take_it() -> None:
    name = {"raw": "سالم", "label": None}
    entry = [degree(major="نظم")]
    card = _values(doc_type="NATIONAL_ID", holder_name_ar=name, degrees=entry)
    assert not takes_arabic_route(_page(), card, TRIGGERS)
    assert not takes_arabic_route(_page("stored"), _values(degrees=entry), TRIGGERS)
    assert not takes_arabic_route(_page(), _values(holder_name_ar=name), TRIGGERS)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("جامعة " * 8, True),
        ("جامعة " * 7, False),
        ("start " + "one two three\n" * 8 + "end", True),
        ("one two three\n" * 7, False),
        (". " * 50, False),
        ("3 " * 50, False),
        ("---- " * 20, False),
        ("", False),
    ],
)
def test_is_looping(text: str, want: bool) -> None:
    assert is_looping(text, 8) is want
