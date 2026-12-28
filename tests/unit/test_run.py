"""``autoscreen inventory`` and ``autoscreen evaluate --run <folder>`` against a fake server."""

import base64
import csv
import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from openpyxl import Workbook
from PIL import Image
from typer.testing import CliRunner

from autoscreen.announcement import load_announcement
from autoscreen.cli import app
from autoscreen.evaluate.run_score import RunCell, run_summary, score_run
from autoscreen.evaluate.truth import TruthProblem, load_truth
from autoscreen.ingest import pages as pages_mod
from autoscreen.ingest.orient import Osd
from autoscreen.models import ApplicantCheck, Confidence, Route
from autoscreen.reference import load_reference
from autoscreen.settings import Settings
from tests.conftest import REPO_ROOT
from tests.unit.fake_ollama import FakeOllama, answer
from tests.unit.page_values import degree, page_values, value
from tests.unit.tables import REFERENCE

NAME, CIVIL, STUDENT = "Salim Secret", "99000201", "20190777"
UUID = "3039ff9c-a9c8-5fec-a2d5-593e6c0e0a11"
ID_FILE, DEGREE_FILE = f"900201_{UUID}id.png", f"900201_Bachelor{UUID}ba.png"
runner = CliRunner()


def tables(folder: Path) -> Path:
    """The test tables as the files a committee would keep."""
    folder.mkdir()
    ref = REFERENCE.model_dump(mode="json")
    parts = {
        "label_words": ref["label_words"],
        "countries": {"countries": ref["countries"]},
        "field_sources": ref["sources"],
        "slot_types": ref["slot_types"],
        "english_equivalents": {
            "status": "NOT_SUPPLIED",
            "names": {k: list(v) for k, v in ref["english_names"].items()},
        },
        "degree_classes": {"en": sorted(ref["degree_classes"]), "ar": []},
    }
    for name, data in parts.items():
        text = yaml.safe_dump(data, allow_unicode=True)
        (folder / f"{name}.yaml").write_text(text, encoding="utf-8")
    return folder


def register(path: Path) -> Path:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(
        ["Sno", "Candidate Name", "ID", "Country", "English"]
        + ["JobCode", "Specialization", "JobType", "Program Code"]
    )
    sheet.append([1, NAME, CIVIL, "Oman", None, "J1", "Physics", "Lecturer Preparing", "P1"])
    book.save(path)
    return path


def brain(body: dict[str, Any]) -> Any:
    """A white page is the ID card, a grey one the certificate."""
    picture = Image.open(io.BytesIO(base64.b64decode(body["messages"][0]["images"][0])))
    name = value(NAME)
    if picture.convert("L").getpixel((5, 5)) == 255:
        got = page_values(
            doc_type="NATIONAL_ID",
            holder_name_en=name,
            civil_id_number=value(CIVIL, "Civil Number"),
            date_of_birth=value("14/03/2001"),
            nationality=value("Omani"),
        )
    else:
        major = "Physics" if body["model"].startswith("qwen") else "Chemistry"
        got = page_values(
            holder_name_en=name,
            civil_id_number=value(STUDENT),
            degrees=[degree(major=major, classification="Very Good", award_date="01/06/2023")],
        )
    return answer(json.dumps(got))


@pytest.fixture
def args(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setattr(pages_mod, "detect", lambda _: Osd(0, 9.0))
    monkeypatch.chdir(REPO_ROOT)
    folder = tmp_path / "in" / "LECTURER_PREP" / NAME
    folder.mkdir(parents=True)
    Image.new("RGB", (800, 1000), "white").save(folder / ID_FILE)
    Image.new("RGB", (800, 1000), "grey").save(folder / DEGREE_FILE)
    with FakeOllama() as server:
        server.brain = brain
        data = settings.model_dump(mode="json")
        data["ollama"]["base_url"] = server.url
        data["paths"]["cache"] = str(tmp_path / "cache")
        (tmp_path / "settings.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
        yield (
            server,
            [
                *("inventory", "--route", "LECTURER_PREP", "--as-of", "2026-12-28"),
                *(
                    "--input",
                    str(tmp_path / "in"),
                    "--register",
                    str(register(tmp_path / "r.xlsx")),
                ),
                *("--settings", str(tmp_path / "settings.yaml")),
                *("--reference", str(tables(tmp_path / "tables"))),
            ],
        )


def table(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_inventory_then_evaluate(
    args: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    server, base = args
    out, again = tmp_path / "run", tmp_path / "again"
    with caplog.at_level(logging.INFO):
        result = runner.invoke(app, [*base, "--out", str(out)])
    assert result.exit_code == 0, result.output
    for private in (NAME, CIVIL, STUDENT, "2001"):
        assert private not in result.output + caplog.text

    # A warm rerun asks nothing and writes the same bytes.
    calls = len(server.chats)
    assert runner.invoke(app, [*base, "--out", str(again)]).exit_code == 0
    assert len(server.chats) == calls
    assert files(again) == files(out)

    check = ApplicantCheck.model_validate_json(
        (out / "applicants" / "900201.json").read_text(encoding="utf-8")
    )
    civil = check.facts.identity.civil_id
    assert civil and (civil.value, civil.confidence) == (CIVIL, Confidence.HIGH)

    rows = {(r["file"].split("/")[-1], r["field"]): r for r in table(out / "fields.csv")}
    dropped = rows[DEGREE_FILE, "civil_id_number"]  # both readers gave the student number
    assert (dropped["value"], dropped["fact"]) == ("", "")
    assert dropped["failed_checks"] == "CHK-CIVIL-ID"
    assert "value_rejected" in {r["code"] for r in table(out / "issues.csv")}
    assert rows[ID_FILE, "civil_id_number"]["fact"] == "y"
    major = rows[DEGREE_FILE, "major"]
    assert (major["confidence"], major["value"]) == ("CONFLICT", "")
    assert (major["first"], major["second"]) == ("Physics", "Chemistry")
    status = {r["requirement"]: r["status"] for r in table(out / "checklist.csv")}
    assert status["national_id"] == status["bachelor_certificate"] == "present"
    assert status["english_proof"] == "missing"

    # The birth date is wrong on purpose here: both readings agree, so it is HIGH.
    truth = tmp_path / "t.csv"
    truth.write_text(
        "file,page,field,correct_value\n"
        f"{ID_FILE},1,date_of_birth,14/03/2002\n{ID_FILE},1,civil_id_number,{CIVIL}\n"
        f"{DEGREE_FILE},1,major,Physics\n{DEGREE_FILE},1,civil_id_number,\n",
        encoding="utf-8",
    )
    scored = runner.invoke(app, ["evaluate", "--run", str(out), "--truth", str(truth)])
    assert scored.exit_code == 0, scored.output
    assert "WRONG AT HIGH CONFIDENCE: 1  (0 on Arabic pages). 1 of them became" in scored.output
    for private in (NAME, CIVIL, STUDENT, "2001"):
        assert private not in scored.output
    outcomes = {(r["field"], r["confidence"]): r["outcome"] for r in table(out / "scored.csv")}
    assert outcomes == {
        ("date_of_birth", "HIGH"): "misread",
        ("civil_id_number", "HIGH"): "right",
        ("civil_id_number", "LOW"): "invented",
        ("major", "CONFLICT"): "right",
    }


def test_screen_writes_the_reports_and_repeats_them(args: Any, tmp_path: Path) -> None:
    server, base = args
    for name in ("run", "again"):
        result = runner.invoke(app, ["screen", *base[1:], "--out", str(tmp_path / name)])
        assert result.exit_code == 0, result.output
        assert NAME not in result.output
    made = files(tmp_path / "run")
    assert {"screening_summary.xlsx", "applicants/900201.html"} <= set(made)
    page = made["applicants/900201.html"].decode("utf-8")
    assert "Documents that disagree" not in page and page.count("data:image/jpeg") == 2
    assert files(tmp_path / "again") == made


def test_an_earlier_run_is_kept(args: Any, tmp_path: Path) -> None:
    server, base = args
    (tmp_path / "run").mkdir()
    result = runner.invoke(app, [*base, "--out", str(tmp_path / "run")])
    assert result.exit_code == 1 and "already exists" in result.output
    assert server.paths == [] and not list((tmp_path / "run").iterdir())


def test_missing_table_stops_before_any_reading(args: Any, tmp_path: Path) -> None:
    server, base = args
    (tmp_path / "tables" / "countries.yaml").unlink()
    result = runner.invoke(app, [*base, "--out", str(tmp_path / "run")])
    assert result.exit_code == 1 and "countries.yaml" in result.output
    assert server.paths == [] and not (tmp_path / "run").exists()


def test_tables_load_as_written(tmp_path: Path) -> None:
    ref = load_reference(tables(tmp_path / "tables"))
    assert ref == REFERENCE
    assert ref.country("سلطنة عُمان") == "OM" and ref.country("Atlantis") is None


@pytest.mark.parametrize("route", [Route.LECTURER_PREP, Route.INTERNAL_REPLACEMENT])
def test_each_route_has_one_announcement(route: Route, tmp_path: Path) -> None:
    folder = REPO_ROOT / "config" / "announcements"
    found = load_announcement(route, folder)
    assert found.route is route
    for path in folder.glob("*.yaml"):  # two files for one route: never a silent choice
        for copy in ("a", "b"):
            (tmp_path / f"{copy}_{path.name}").write_bytes(path.read_bytes())
    with pytest.raises(ValueError, match="2 announcement files"):
        load_announcement(route, tmp_path)


def row(**cells: str) -> dict[str, str]:
    empty = dict.fromkeys(
        ("file", "route", "field", "degree_level", "printed", "confidence", "fact")
        + ("first", "second", "failed_checks", "flags"),
        "",
    )
    return {**empty, "file": "a.pdf", "page": "1", "route": "image", **cells}


def cells_of(rows: list[dict[str, str]], truth: str, tmp_path: Path) -> list[RunCell]:
    path = tmp_path / "t.csv"
    path.write_text(f"file,page,field,correct_value\n{truth}", encoding="utf-8")
    return list(score_run(rows, load_truth([path])))


def test_a_failed_page_is_unread_and_an_empty_one_missed(tmp_path: Path) -> None:
    truth = "a.pdf,1,major,Physics\n"
    read = cells_of([row(field="doc_type")], truth, tmp_path)
    failed = cells_of([row(field="doc_type", flags="second_failed")], truth, tmp_path)
    assert [c.kind for c in read + failed] == ["missed", "unread"]
    assert "not found: 0 missed, 1 unread" in run_summary(failed)


def test_the_highest_degree_on_the_page_is_scored(tmp_path: Path) -> None:
    rows = [
        row(field="major", degree_level=level, printed=m, first=m, second=m, confidence="HIGH")
        for level, m in (("BACHELOR", "Physics"), ("MASTER", "Optics"))
    ]
    got = cells_of(rows, "a.pdf,1,major,Optics\n", tmp_path)
    assert [(c.kind, c.printed) for c in got] == [("right", "Optics")]


def test_two_files_of_one_name_cannot_be_scored(tmp_path: Path) -> None:
    rows = [row(field="doc_type"), row(field="doc_type", file="other/a.pdf")]
    with pytest.raises(TruthProblem):
        cells_of(rows, "a.pdf,1,major,Physics\n", tmp_path)


def test_input_without_the_route_folder_stops_clearly(args: Any, tmp_path: Path) -> None:
    _, base = args
    base[base.index("--input") + 1] = str(tmp_path / "in" / "LECTURER_PREP")
    result = runner.invoke(app, [*base, "--out", str(tmp_path / "run")])
    assert result.exit_code == 1 and "route folder not found: LECTURER_PREP" in result.output


@pytest.mark.parametrize("kind", ["column", "not_excel"])
def test_an_unusable_register_stops_clearly(args: Any, tmp_path: Path, kind: str) -> None:
    bad = tmp_path / "bad.xlsx"
    if kind == "column":
        book = Workbook()
        sheet = book.active
        assert sheet is not None
        sheet.append(["Sno", "Candidate Name"])
        book.save(bad)
    else:
        bad.write_text("not a workbook", encoding="utf-8")
    _, base = args
    base[0], base[base.index("--register") + 1] = "screen", str(bad)
    result = runner.invoke(app, [*base, "--out", str(tmp_path / "run")])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    expected = "missing column(s): ID" if kind == "column" else "cannot be opened"
    assert expected in result.output
    assert not (tmp_path / "run").exists()


def test_screen_adds_the_rules(args: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    server, base = args
    base[0] = "screen"
    out, again = tmp_path / "run", tmp_path / "again"
    with caplog.at_level(logging.INFO):
        result = runner.invoke(app, [*base, "--out", str(out)])
    assert result.exit_code == 0, result.output
    for private in (NAME, CIVIL, STUDENT, "2001"):
        assert private not in result.output + caplog.text
    assert "1  applicants NEEDS_REVIEW" in result.output
    assert "Not supplied yet: gpa_scales.yaml" in result.output

    calls = len(server.chats)
    assert runner.invoke(app, [*base, "--out", str(again)]).exit_code == 0
    assert len(server.chats) == calls and files(again) == files(out)

    (one,) = table(out / "screening.csv")
    assert (one["applicant"], one["classification"]) == ("900201", "NEEDS_REVIEW")
    rules = {r["rule"]: r for r in table(out / "rules.csv")}
    age = rules["LP-AGE"]
    assert (age["status"], age["value"], age["printed"]) == ("PASS", "2001-03-14", "14/03/2001")
    assert age["file"].endswith(ID_FILE) and age["page"] == "1"
    assert rules["LP-MED"]["status"] == "NOT_ASSESSED"
    saved = ApplicantCheck.model_validate_json((out / "applicants/900201.json").read_text("utf-8"))
    assert saved.screening and saved.screening.classification == "NEEDS_REVIEW"
    hashes = json.loads((out / "run.json").read_text("utf-8"))["config_hashes"]
    assert "countries.yaml" in hashes["reference"]
    assert "lecturer_prep_2025-08-31.yaml" in hashes["announcements"]


def test_check_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)
    folder = tables(tmp_path / "tables")
    result = runner.invoke(app, ["check-config", "--reference", str(folder)])
    assert result.exit_code == 0, result.output
    assert "LECTURER_PREP: 14 rules" in result.output and "valid" in result.output
    assert "ACADEMIC_FACULTY: no criteria supplied yet" in result.output
    assert "Not supplied yet: rankings/" in result.output
    (folder / "countries.yaml").unlink()
    broken = runner.invoke(app, ["check-config", "--reference", str(folder)])
    assert broken.exit_code == 1 and "countries.yaml" in broken.output
