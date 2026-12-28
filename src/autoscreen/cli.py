"""AutoScreen command-line interface.

Commands whose stages are not built yet are stubs. Console output shows progress and counts only,
never personal data.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from pydantic import ValidationError

from autoscreen.announcement import load_announcement
from autoscreen.evaluate.report import summary, write_cells
from autoscreen.evaluate.run_score import (
    DETAILS,
    load_fields,
    run_summary,
    score_run,
    write_run_cells,
)
from autoscreen.evaluate.score import score
from autoscreen.evaluate.truth import TruthProblem, load_truth
from autoscreen.ingest.loose import InputProblem
from autoscreen.ingest.orient import OrientationToolError
from autoscreen.llm.client import OllamaSetupError, ServerUnreachable
from autoscreen.models import Route
from autoscreen.pipeline import check_route
from autoscreen.read.common import ReadingPrompts
from autoscreen.read.run import read_files
from autoscreen.read.table import load_rows, write_rows
from autoscreen.reference import DEFAULT_REFERENCE_DIR, load_reference
from autoscreen.report.run_folder import write_run
from autoscreen.settings import DEFAULT_SETTINGS_PATH, Settings, load_settings

app = typer.Typer(
    name="autoscreen",
    help="Decision support for screening UTAS academic applicants. "
    "The committee makes every final decision.",
    no_args_is_help=True,
    add_completion=False,
)

NOT_IMPLEMENTED_EXIT = 2

RouteOpt = Annotated[Route, typer.Option("--route", help="Recruitment route to screen.")]
InputOpt = Annotated[Path, typer.Option("--input", help="Folder with the applicant files.")]
RegisterOpt = Annotated[Path, typer.Option("--register", help="Applicant register (xlsx).")]
OutOpt = Annotated[
    Path | None, typer.Option("--out", help="Run folder (default runs/<timestamp>_<route>/).")
]
SettingsOpt = Annotated[Path, typer.Option("--settings", help="Settings YAML.")]
RunOpt = Annotated[Path, typer.Option("--run", help="Run folder.")]


def _not_implemented(phase: int) -> NoReturn:
    typer.echo(f"not implemented (build phase {phase})", err=True)
    raise typer.Exit(code=NOT_IMPLEMENTED_EXIT)


def _log_progress() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _stop(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(code=1)


@app.command()
def inventory(
    route: RouteOpt,
    input: InputOpt,
    register: RegisterOpt,
    out: OutOpt = None,
    as_of: Annotated[
        datetime | None,
        typer.Option("--as-of", formats=["%Y-%m-%d"], help="Date for the date checks (today)."),
    ] = None,
    reference: Annotated[
        Path, typer.Option("--reference", help="Folder with the reference tables.")
    ] = DEFAULT_REFERENCE_DIR,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Stages 0 to 3, without rules: checked values, documents, duplicates, missing items."""
    today = as_of.date() if as_of else date.today()
    folder = out or Path("runs") / f"{datetime.now():%Y%m%d-%H%M%S}_{route.value}"
    if folder.exists():
        _stop("The run folder already exists. An earlier run is never overwritten.")
    if not input.is_dir() or not register.is_file():
        _stop("The --input folder or the --register file does not exist.")
    try:
        cfg, announcement = load_settings(settings), load_announcement(route)
        ref = load_reference(reference)
    except (OSError, ValueError) as error:
        _stop(f"The configuration cannot be used: {error}")
    _log_progress()
    try:
        done = check_route(input, register, announcement, ref, cfg, ReadingPrompts.load(), today)
    except ServerUnreachable as error:
        _stop(f"{error}. Finished pages are kept; run the same command again to continue.")
    except (FileNotFoundError, OllamaSetupError, OrientationToolError) as error:
        _stop(str(error))
    info = {
        "announcement_id": announcement.announcement_id,
        "as_of": today.isoformat(),
        "counts": done.counts,
        "route": route.value,
    }
    write_run(folder, done.applicants, done.issues, info, ref)
    for name, count in {**done.counts, **done.calls}.items():
        typer.echo(f"{count:>6}  {name}")
    typer.echo("Run folder written. Its files hold applicant data.")


@app.command()
def read(
    input: Annotated[
        list[Path], typer.Option("--input", help="Folder or file to read; may be repeated.")
    ],
    out: Annotated[Path, typer.Option("--out", help="Readings CSV to write.")],
    arabic_field_reader: Annotated[
        str | None,
        typer.Option("--arabic-field-reader", help="Model that picks fields on Arabic pages."),
    ] = None,
    only_arabic: Annotated[
        bool, typer.Option("--only-arabic", help="Write only pages that take the Arabic route.")
    ] = False,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Stages 0 to 2 only: write both readings of every page to a CSV."""
    if out.exists():
        _stop("The --out file already exists. Choose another name.")
    if not out.absolute().parent.is_dir():
        _stop("The folder for --out does not exist.")
    cfg = load_settings(settings)
    if arabic_field_reader is not None:
        data = cfg.model_dump()
        data["models"]["arabic_field_reader"] = arabic_field_reader
        try:
            cfg = Settings.model_validate(data)
        except ValidationError as error:
            _stop(f"--arabic-field-reader: {error.errors()[0]['msg']}")
    _log_progress()
    try:
        run = read_files(input, cfg, Path(cfg.paths.cache), ReadingPrompts.load(), only_arabic)
    except ServerUnreachable as error:
        _stop(f"{error}. Finished pages are kept; run the same command again to continue.")
    except (InputProblem, OllamaSetupError, OrientationToolError) as error:
        _stop(str(error))
    write_rows(out, run.rows)
    for name, count in run.counts.items():
        typer.echo(f"{count:>6}  {name}")
    typer.echo("Readings written. The file holds applicant data.")


@app.command()
def screen(
    route: RouteOpt,
    input: InputOpt,
    register: RegisterOpt,
    out: OutOpt = None,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Full pipeline: read, cross-check, apply rules, report."""
    _not_implemented(6)


@app.command("import-review")
def import_review(
    run: RunOpt,
    workbook: Annotated[Path, typer.Option("--workbook", help="Committee-reviewed xlsx.")],
) -> None:
    """Record committee decisions from a reviewed workbook into review.json."""
    _not_implemented(6)


@app.command()
def evaluate(
    run: Annotated[Path, typer.Option("--run", help="Run folder or readings CSV.")],
    truth: Annotated[
        list[Path], typer.Option("--truth", help="Reference values CSV; may be repeated.")
    ],
) -> None:
    """Score a run or a readings file against reference values. Shows counts only."""
    if run.is_dir():
        try:
            cells = score_run(load_fields(run), load_truth(truth))
        except (TruthProblem, ValueError, OSError) as error:
            _stop(f"Cannot score: {error}")
        typer.echo(run_summary(cells))
        write_run_cells(run / DETAILS, cells)
        typer.echo(f"\nValues and places are in {DETAILS} in the run folder: applicant data.")
        return
    try:
        result = score(load_rows(run), load_truth(truth))
    except (TruthProblem, ValueError, OSError) as error:
        _stop(f"Cannot score: {error}")
    typer.echo(summary(result))
    details = run.with_name(f"{run.stem}_scored.csv")
    write_cells(details, result)
    typer.echo(f"\nValues and places are in {details.name}, beside the readings: applicant data.")


@app.command("check-config")
def check_config(
    config_dir: Annotated[Path, typer.Option("--config-dir", help="Config folder.")] = Path(
        "config"
    ),
) -> None:
    """Validate announcement and reference files; list missing reference data."""
    _not_implemented(5)
