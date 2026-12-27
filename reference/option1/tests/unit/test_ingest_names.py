from autoscreen.ingest.names import name_key, normalize_folder_name


def test_collapse_double_space_and_trim() -> None:
    assert normalize_folder_name(" Hamad  Saif Al Wardi ") == "Hamad Saif Al Wardi"


def test_nfkc_and_unusual_spaces() -> None:
    assert normalize_folder_name("Ｈａｍａｄ\u00a0Saif\tAl Wardi") == "Hamad Saif Al Wardi"


def test_name_key_casefolds() -> None:
    assert name_key("HAMAD  saif Al Wardi") == "hamad saif al wardi"
