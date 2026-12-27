from pathlib import Path

import pytest

from autoscreen.evaluate.truth import Truth, TruthProblem, load_truth

HEAD = "file,page,model,field,value,correct (y/n),correct_value,normalized_value"


def _load(tmp_path: Path, *rows: str, head: str = HEAD, encoding: str = "utf-8-sig") -> Truth:
    path = tmp_path / "truth.csv"
    path.write_text("\n".join((head, *rows)), encoding=encoding)
    return load_truth([path])


def test_trial_names_paths_and_repeats(tmp_path: Path) -> None:
    truth = _load(
        tmp_path,
        r"trial\sub\a.pdf,1,qwen,award_or_graduation_date,x,n,15/06/2018,2018-06-15",
        "other/a.pdf,1,gemma,award_or_graduation_date,15/06/2018,y,15/06/2018,2018-06-15",
        "a.pdf,1,qwen,cumulative_gpa,,,,",
        "a.pdf,1,qwen,english_test_overall,7,n,,",
        "a.pdf,1,qwen,doc_type,IELTS,y,IELTS,",
        "a.pdf,2,qwen,ERROR,cut off,,,",
    )
    assert set(truth) == {("a.pdf", 1)}
    page = truth["a.pdf", 1]
    assert set(page) == {"award_date", "gpa", "english_test.overall", "doc_type"}
    assert page["award_date"].accepted == ("15/06/2018", "2018-06-15")
    assert page["gpa"].accepted == ()
    assert page["doc_type"].accepted == ("IELTS_TRF",)


def test_different_correct_values_stop_without_quoting_them(tmp_path: Path) -> None:
    with pytest.raises(TruthProblem) as caught:
        _load(tmp_path, "a.pdf,1,q,major,,n,Physics,", "a.pdf,1,g,major,,n,Chemistry,")
    message = str(caught.value)
    assert "rows 2 and 3" in message and "major" in message
    assert "Physics" not in message and "a.pdf" not in message


def test_one_blank_and_one_filled_correct_value_differ(tmp_path: Path) -> None:
    with pytest.raises(TruthProblem):
        _load(tmp_path, "a.pdf,1,q,major,,n,Physics,", "a.pdf,1,g,major,x,n,,")


def test_unknown_field_stops(tmp_path: Path) -> None:
    with pytest.raises(TruthProblem, match="shoe_size"):
        _load(tmp_path, "a.pdf,1,q,shoe_size,,,9,")


def test_optional_needs_a_value_a_blank_answer_and_a_blank_mark(tmp_path: Path) -> None:
    page = _load(
        tmp_path,
        "a.pdf,1,q,major,,,Physics,",
        "a.pdf,1,q,institution,,n,North,",
        "a.pdf,1,q,degree_title,BSc,,BSc,",
    )["a.pdf", 1]
    assert [page[f].optional for f in ("major", "institution", "degree_title")] == [
        *(True, False, False)
    ]


def test_without_answer_and_mark_columns_nothing_is_optional(tmp_path: Path) -> None:
    head = "file,page,field,correct_value,also_correct"
    page = _load(tmp_path, "a.pdf,1,major,Physics,فيزياء", head=head)["a.pdf", 1]
    assert not page["major"].optional
    assert page["major"].accepted == ("Physics", "فيزياء")


def test_other_delimiter_and_excels_arabic_encoding(tmp_path: Path) -> None:
    head = "file;page;field;correct_value"
    truth = _load(tmp_path, "a.pdf;1;major;فيزياء", head=head, encoding="cp1256")
    assert truth["a.pdf", 1]["major"].accepted == ("فيزياء",)


def test_missing_column_and_bad_page(tmp_path: Path) -> None:
    with pytest.raises(TruthProblem, match="correct_value"):
        _load(tmp_path, "a.pdf,1,major", head="file,page,field")
    with pytest.raises(TruthProblem, match="row 2"):
        _load(tmp_path, "a.pdf,one,q,major,,n,Physics,")
