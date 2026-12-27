from pathlib import Path

from typer.testing import CliRunner

from autoscreen.classify.listing import format_rows, unknown_rows
from autoscreen.cli import app
from autoscreen.models import (
    Applicant,
    DocCandidate,
    DocType,
    Document,
    IngestResult,
    Route,
    SourceFile,
    Stage1Result,
)


def _sf(file_id: str, name: str, slot: str | None) -> SourceFile:
    return SourceFile(file_id=file_id, applicant_folder="Test Person", rel_path=f"R/T/{file_id}",
                      sha256="0" * 64, size=1, ext="pdf", real_format="pdf", slot_label=slot,
                      original_name=name)  # fmt: skip


def _doc(file_id: str, t: DocType, pages: tuple[int, ...], **kw: object) -> Document:
    doc_id = f"{file_id}#p{pages[0]}-{pages[-1]}" if pages else f"{file_id}#unreadable"
    conf = 0.0 if t == DocType.UNKNOWN else 0.9
    return Document(doc_id=doc_id, applicant_id="900001", file_id=file_id, pages=pages,
                    doc_type=t, confidence=conf, **kw)  # type: ignore[arg-type]  # fmt: skip


STAGE1 = Stage1Result(
    route=Route.LECTURER_PREP,
    documents=(
        _doc("F1", DocType.NATIONAL_ID, (1,)),
        _doc(
            "F2",
            DocType.UNKNOWN,
            (1, 2),
            slot_label="IELTS",
            flags=("slot_conflict",),
            candidates=(
                DocCandidate(doc_type=DocType.OTHER_CERT, score=2.5),
                DocCandidate(doc_type=DocType.IELTS_TRF, score=1.75),
                DocCandidate(doc_type=DocType.CV, score=0.5),
            ),
        ),  # fmt: skip
        _doc("F3", DocType.UNREADABLE, (), flags=("unreadable",)),
    ),
)
INGEST = IngestResult(
    route=Route.LECTURER_PREP,
    applicants=(
        Applicant(
            applicant_id="900001",
            route=Route.LECTURER_PREP,
            folder_name="Test Person",
            files=(
                _sf("F1", "id.jpg", None),
                _sf("F2", "Test_Person_cert.pdf", "IELTS"),
                _sf("F3", "broken.pdf", "Master"),
            ),
        ),  # fmt: skip
    ),
    ocr_fingerprint="x",
)


def test_rows_unknown_and_unreadable() -> None:
    rows = unknown_rows(STAGE1)
    assert [(r.doc_id, r.doc_type, r.pages, r.slot, r.flags) for r in rows] == [
        ("F2#p1-2", "UNKNOWN", "1-2", "IELTS", "slot_conflict"),
        ("F3#unreadable", "UNREADABLE", "-", "-", "unreadable"),
    ]
    assert rows[0].top_candidates == "OTHER_CERT 2.5, IELTS_TRF 1.75"  # top two only
    assert rows[1].top_candidates == "no candidates"
    assert all(r.file_name is None for r in rows)


def test_rows_unknown_only_and_file_names() -> None:
    rows = unknown_rows(STAGE1, INGEST, include_unreadable=False)
    assert [(r.doc_id, r.file_name) for r in rows] == [("F2#p1-2", "Test_Person_cert.pdf")]


def test_format_has_header_and_count() -> None:
    lines = format_rows(unknown_rows(STAGE1)).splitlines()
    assert lines[0].split()[:3] == ["applicant", "document", "type"]
    assert "file name" not in lines[0]
    assert lines[-1] == "2 document(s)"
    assert format_rows([]).splitlines()[-1] == "0 document(s)"


def _run_dir(tmp_path: Path) -> Path:
    (tmp_path / "classification.json").write_text(STAGE1.to_json(), encoding="utf-8")
    (tmp_path / "ingest.json").write_text(INGEST.to_json(), encoding="utf-8")
    return tmp_path


def test_cli_hides_file_names_by_default(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["unknowns", "--run", str(_run_dir(tmp_path))])
    assert result.exit_code == 0, result.output
    assert "F2#p1-2" in result.output and "F3#unreadable" in result.output
    assert "Test_Person" not in result.output and "Test Person" not in result.output


def test_cli_options(tmp_path: Path) -> None:
    run = _run_dir(tmp_path)
    result = CliRunner().invoke(app, ["unknowns", "--run", str(run), "--no-unreadable",
                                      "--file-names"])  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "Test_Person_cert.pdf" in result.output
    assert "F3#unreadable" not in result.output
    assert result.output.strip().endswith("1 document(s)")


def test_cli_missing_run_folder(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["unknowns", "--run", str(tmp_path / "nope")])
    assert result.exit_code == 1
    assert "inventory --out" in result.output
