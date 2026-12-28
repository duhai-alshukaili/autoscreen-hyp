import pytest

from autoscreen.verify.mrz import check_digit, read_zone

LINES = (
    "IDOMN99000101<4<<<<<<<<<<<<<<<",
    "0103141M2902142OMN<<<<<<<<<<<2",
    "AL<WARDI<<HAMAD<SAIF<<<<<<<<<<",
)


def test_check_digit_of_the_icao_examples() -> None:
    # Doc 9303 part 3, appendix A: 520727 gives 3, AB2134<<< gives 5.
    assert (check_digit("520727"), check_digit("AB2134<<<")) == (3, 5)


def test_valid_zone() -> None:
    zone = read_zone(LINES, 2026)
    assert zone is not None and zone.valid
    assert (zone.document_number, zone.date_of_birth, zone.nationality) == (
        *("99000101", "2001-03-14", "OMN"),
    )


def test_missing_filler_is_not_added_but_the_fixed_fields_still_check() -> None:
    zone = read_zone((LINES[0][:-1], LINES[1][:20] + LINES[1][21:]), 2026)
    assert zone is not None and zone.valid


@pytest.mark.parametrize(
    "second",
    [
        "0103151M2902142OMN<<<<<<<<<<<2",  # birth date altered
        "0103141M2902152OMN<<<<<<<<<<<2",  # expiry altered
        "O103141M2902142OMN<<<<<<<<<<<2",  # letter O for zero
        "0103141M2902142OMN<<<<<<<<<<<3",  # overall digit altered
        "0113141M2902149OMN<<<<<<<<<<<2",
    ],
)
def test_one_wrong_character_makes_the_zone_invalid(second: str) -> None:
    zone = read_zone((LINES[0], second), 2026)
    assert zone is not None and not zone.valid


def test_altered_document_number() -> None:
    zone = read_zone(("IDOMN99000102<4<<<<<<<<<<<<<<<", LINES[1]), 2026)
    assert zone is not None and not zone.valid


def test_other_text_is_no_zone() -> None:
    for lines in ((), ("OMAN",), ("AL", "WARDI"), ("20190105",), LINES[:1], LINES[1:]):
        assert read_zone(lines, 2026) is None


def test_century_is_the_latest_that_is_not_in_the_future() -> None:
    first, second = LINES[0], "850829" + str(check_digit("850829")) + LINES[1][7:]
    zone = read_zone((first[:29], second[:29]), 2026)
    assert zone is not None and zone.date_of_birth == "1985-08-29"
