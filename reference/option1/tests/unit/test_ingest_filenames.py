import pytest

from autoscreen.ingest.filenames import parse_file_name

SLOTS = ("Bachelor", "Bachelor_Tanscript_", "Master", "Master_Tanscript_", "IELTS")
U = "3039ff9c-a9c8-5fec-a2d5-593e6c0e0a11"


@pytest.mark.parametrize("slot", SLOTS)
def test_every_slot_label(slot: str) -> None:
    p = parse_file_name(f"900101_{slot}{U}doc.pdf", SLOTS)
    assert p.application_number == "900101"
    assert p.slot_label == slot
    assert p.upload_uuid == U
    assert p.original_name == "doc.pdf"
    assert p.flags == ()


def test_missing_slot() -> None:
    p = parse_file_name(f"900101_{U}civil_id.jpg", SLOTS)
    assert p.slot_label is None
    assert p.original_name == "civil_id.jpg"
    assert p.flags == ()


def test_arabic_original_name() -> None:
    p = parse_file_name(f"900103_Bachelor{U}شهادة_البكالوريوس.png", SLOTS)
    assert p.slot_label == "Bachelor"
    assert p.original_name == "شهادة_البكالوريوس.png"


def test_unparsable_name_keeps_whole_name() -> None:
    p = parse_file_name("scan 2.pdf", SLOTS)
    assert p.application_number is None
    assert p.slot_label is None
    assert p.upload_uuid is None
    assert p.original_name == "scan 2.pdf"
    assert p.flags == ("filename_unparsed",)


def test_name_without_original_part_is_unparsed() -> None:
    p = parse_file_name(f"900101_{U}", SLOTS)
    assert p.flags == ("filename_unparsed",)
    assert p.original_name == f"900101_{U}"


def test_correct_spelling_is_not_a_known_slot() -> None:
    """The portal's label is 'Tanscript'; match it as is."""
    p = parse_file_name(f"900101_Bachelor_Transcript_{U}t.pdf", SLOTS)
    assert p.slot_label == "Bachelor_Transcript_"
    assert p.flags == ("unknown_slot_label",)


def test_uppercase_uuid_accepted() -> None:
    p = parse_file_name(f"900101_IELTS{U.upper()}IELTS.PDF", SLOTS)
    assert p.slot_label == "IELTS"
    assert p.upload_uuid == U.upper()
    assert p.original_name == "IELTS.PDF"
