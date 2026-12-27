from autoscreen.classify.evaluate import confusion_matrix, cross_level_errors, format_matrix


def test_matrix_and_cross_level() -> None:
    m = confusion_matrix(
        [
            ("BACHELOR_CERT", "BACHELOR_CERT"),
            ("BACHELOR_CERT", "MASTER_CERT"),  # cross-level
            ("MASTER_TRANSCRIPT", "BACHELOR_TRANSCRIPT"),  # cross-level
            ("BACHELOR_CERT", "BACHELOR_TRANSCRIPT"),  # same level, wrong kind
            ("PHD_CERT", "UNKNOWN"),  # preferred failure
            ("CV", "MASTER_CERT"),  # not a degree label
        ]
    )
    assert m[("BACHELOR_CERT", "BACHELOR_CERT")] == 1
    assert cross_level_errors(m) == 2


def test_format_lists_rows_and_summary() -> None:
    text = format_matrix(confusion_matrix([("CV", "CV"), ("CV", "UNKNOWN")]))
    lines = text.splitlines()
    assert lines[0].split() == ["label", "\\", "detected", "CV", "UNKNOWN"]
    assert lines[1].split() == ["CV", "1", "1"]
    assert lines[-1] == "correct 1/2; cross-level degree errors 0"
