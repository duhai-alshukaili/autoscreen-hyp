"""``autoscreen read`` and ``autoscreen evaluate`` against a fake server."""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from PIL import Image
from typer.testing import CliRunner

from autoscreen.cli import app
from autoscreen.ingest import pages as pages_mod
from autoscreen.ingest.orient import Osd
from autoscreen.read.table import load_rows
from autoscreen.settings import Settings
from tests.conftest import REPO_ROOT
from tests.unit.fake_ollama import FakeOllama, answer
from tests.unit.page_values import degree, page_values, value

NAME = "Salim Secret"
runner = CliRunner()


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOllama]:
    monkeypatch.setattr(pages_mod, "detect", lambda _: Osd(0, 9.0))
    monkeypatch.chdir(REPO_ROOT)

    def brain(body: dict[str, Any]) -> Any:
        if body["model"] == "nuqta-ocr":
            return answer("التخصص: فيزياء")
        arabic = body["messages"][0].get("images") is None or body["model"].startswith("qwen")
        major = "فيزياء" if arabic else "Physics"
        got = page_values(holder_name_en=value(NAME), degrees=[degree(major=major, gpa="3.1")])
        return answer(json.dumps(got))

    with FakeOllama() as server:
        server.brain = brain
        yield server


@pytest.fixture
def base(fake: FakeOllama, settings: Settings, tmp_path: Path) -> list[str]:
    data = settings.model_dump(mode="json")
    data["ollama"]["base_url"] = fake.url
    data["paths"]["cache"] = str(tmp_path / "cache")
    (tmp_path / "settings.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    folder = tmp_path / "in" / NAME
    folder.mkdir(parents=True)
    Image.new("RGB", (800, 1000), "white").save(folder / f"{NAME}.png")
    (folder / "broken.pdf").write_bytes(b"%PDF-nothing")
    return ["read", "--settings", str(tmp_path / "settings.yaml"), "--input", str(tmp_path / "in")]


def test_read_then_evaluate_show_counts_only(
    base: list[str], fake: FakeOllama, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    out, again = tmp_path / "r.csv", tmp_path / "again.csv"
    with caplog.at_level(logging.INFO):
        result = runner.invoke(app, [*base, "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert NAME not in result.output + caplog.text
    assert "1  pages on the Arabic route" in result.output
    rows = load_rows(out)
    assert [(r.role, r.route) for r in rows if r.field == "major"] == [
        *(("first", "arabic"), ("image_reading_1", "image"), ("second", "image"))
    ]
    lost = [(r.file, r.role, r.flags) for r in rows if r.field == "READ_FAILED"]
    assert lost == [(f"{NAME}/broken.pdf", role, "unreadable") for role in ("first", "second")]

    # A warm rerun asks nothing and writes the same bytes.
    calls = len(fake.chats)
    assert runner.invoke(app, [*base, "--out", str(again)]).exit_code == 0
    assert len(fake.chats) == calls
    assert again.read_bytes() == out.read_bytes()

    truth = tmp_path / "t.csv"
    truth.write_text(
        f"file,page,field,correct_value\n{NAME}.png,1,major,فيزياء\n{NAME}.png,1,gpa,3.10\n",
        encoding="utf-8",
    )
    scored = runner.invoke(app, ["evaluate", "--run", str(out), "--truth", str(truth)])
    assert scored.exit_code == 0, scored.output
    assert NAME not in scored.output and "3.1" not in scored.output
    assert "1 page(s) scored, 1 of them on the Arabic route" in scored.output
    assert "Physics" in (tmp_path / "r_scored.csv").read_text("utf-8-sig")


def test_only_arabic_with_another_field_reader(
    base: list[str], fake: FakeOllama, tmp_path: Path
) -> None:
    out = tmp_path / "r.csv"
    reader = ["--only-arabic", "--arabic-field-reader", "qwen3-vl:8b-instruct"]
    assert runner.invoke(app, [*base, *reader, "--out", str(out)]).exit_code == 0
    models = [c["model"].split(":")[0] for c in fake.chats]
    assert models == ["qwen3-vl", "nuqta-ocr", "qwen3-vl", "gemma4"]
    assert {r.file for r in load_rows(out)} == {f"{NAME}/{NAME}.png"}


def test_cloud_model_is_refused_as_field_reader(
    base: list[str], fake: FakeOllama, tmp_path: Path
) -> None:
    args = [*base, "--out", str(tmp_path / "r.csv"), "--arabic-field-reader", "big:cloud"]
    result = runner.invoke(app, args)
    assert result.exit_code == 1 and "cloud model" in result.output
    assert fake.paths == []


def test_existing_output_is_kept(base: list[str], fake: FakeOllama, tmp_path: Path) -> None:
    out = tmp_path / "r.csv"
    out.write_text("mine")
    assert runner.invoke(app, [*base, "--out", str(out)]).exit_code == 1
    assert out.read_text() == "mine" and fake.paths == []


def test_lost_server_stops_with_a_clear_message(
    base: list[str], fake: FakeOllama, tmp_path: Path
) -> None:
    fake.brain = lambda _: "drop"
    result = runner.invoke(app, [*base, "--out", str(tmp_path / "r.csv")])
    assert result.exit_code == 1
    assert "run the same command again" in result.output
    assert not (tmp_path / "r.csv").exists()


def test_evaluate_refuses_what_it_cannot_score(tmp_path: Path) -> None:
    truth = tmp_path / "t.csv"
    truth.write_text("file,page,field,correct_value\n")
    args = ["evaluate", "--truth", str(truth), "--run"]
    result = runner.invoke(app, [*args, str(tmp_path)])
    assert result.exit_code == 1 and "no fields.csv" in result.output
    assert runner.invoke(app, [*args, str(truth)]).exit_code == 1


def test_made_up_truth_file_loads(tmp_path: Path) -> None:
    from autoscreen.evaluate.truth import load_truth
    from tests.fixtures.make_truth import main

    main(tmp_path / "t.csv")
    assert len(load_truth([tmp_path / "t.csv"])) == 94
