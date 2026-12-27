from autoscreen.ingest.dedup import mark_duplicates, shared_across_applicants
from autoscreen.models import SourceFile


def sf(file_id: str, rel: str, sha: str, slot: str | None = None) -> SourceFile:
    return SourceFile(
        file_id=file_id,
        applicant_folder="A",
        rel_path=rel,
        sha256=sha,
        size=1,
        ext="pdf",
        original_name=rel.rsplit("/", 1)[-1],
        slot_label=slot,
    )


def test_identical_bytes_under_two_names() -> None:
    files = [
        sf("F2", "R/A/2_Bachelor_Tanscript_x.pdf", "aa", "Bachelor_Tanscript_"),
        sf("F1", "R/A/1_Bachelor_x.pdf", "aa", "Bachelor"),
    ]
    out = {f.file_id: f for f in mark_duplicates(files)}
    assert out["F1"].duplicate_of is None  # first by sorted path is canonical
    assert out["F2"].duplicate_of == "F1"
    assert out["F2"].slot_label == "Bachelor_Tanscript_"  # slot labels of copies kept


def test_output_sorted_by_path_regardless_of_input_order() -> None:
    files = [sf("F2", "R/A/b.pdf", "aa"), sf("F1", "R/A/a.pdf", "aa")]
    assert [f.file_id for f in mark_duplicates(files)] == ["F1", "F2"]


def test_three_copies_point_to_first() -> None:
    files = [sf("F3", "R/A/c.pdf", "aa"), sf("F1", "R/A/a.pdf", "aa"), sf("F2", "R/A/b.pdf", "aa")]
    out = {f.file_id: f.duplicate_of for f in mark_duplicates(files)}
    assert out == {"F1": None, "F2": "F1", "F3": "F1"}


def test_same_name_different_bytes_not_duplicates() -> None:
    files = [sf("F1", "R/A/x/IELTS.pdf", "aa"), sf("F2", "R/A/y/IELTS.pdf", "bb")]
    assert all(f.duplicate_of is None for f in mark_duplicates(files))


def test_shared_across_applicants() -> None:
    shared = shared_across_applicants(
        {
            "900001": [sf("F1", "R/A/a.pdf", "aa"), sf("F2", "R/A/b.pdf", "aa")],
            "900002": [sf("F3", "R/B/a.pdf", "aa"), sf("F4", "R/B/c.pdf", "cc")],
            "900003": [sf("F5", "R/C/d.pdf", "dd")],
        }
    )
    assert shared == {"aa": ("900001", "900002")}
