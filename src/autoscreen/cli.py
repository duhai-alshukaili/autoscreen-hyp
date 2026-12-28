"""AutoScreen command-line interface.

Commands whose stages are not built yet are stubs. Console output shows progress and counts only,
never personal data.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, NoReturn
from zipfile import BadZipFile

import typer
import yaml
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from autoscreen.announcement import (
    DEFAULT_ANNOUNCEMENT_DIR,
    announcement_files,
    load_announcement,
)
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
from autoscreen.ingest.register import RegisterError
from autoscreen.llm.client import OllamaSetupError, ServerUnreachable
from autoscreen.models import Route
from autoscreen.pipeline import check_route
from autoscreen.read.common import ReadingPrompts
from autoscreen.read.run import read_files
from autoscreen.read.table import load_rows, write_rows
from autoscreen.reference import DEFAULT_REFERENCE_DIR, load_reference
from autoscreen.report.html import write_pages
from autoscreen.report.run_folder import write_run
from autoscreen.report.workbook import WORKBOOK, write_workbook
from autoscreen.rules.import_ranking import read_workbook, write_editions
from autoscreen.rules.tables import WHY, RuleTables, load_tables, missing_tables, proposed_tables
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


AsOfOpt = Annotated[
    datetime | None,
    typer.Option("--as-of", formats=["%Y-%m-%d"], help="Date for the date checks (today)."),
]
ReferenceOpt = Annotated[
    Path, typer.Option("--reference", help="Folder with the reference tables.")
]


def _hashes(paths: Iterable[Path], root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(paths)
    }


def _run_route(
    route: Route,
    input: Path,
    register: Path,
    out: Path | None,
    as_of: datetime | None,
    reference: Path,
    settings: Path,
    with_rules: bool,
) -> None:
    today = as_of.date() if as_of else date.today()
    folder = out or Path("runs") / f"{datetime.now():%Y%m%d-%H%M%S}_{route.value}"
    if folder.exists():
        _stop("The run folder already exists. An earlier run is never overwritten.")
    if not input.is_dir() or not register.is_file():
        _stop("The --input folder or the --register file does not exist.")
    try:
        cfg, announcement = load_settings(settings), load_announcement(route)
        ref = load_reference(reference)
        tables = load_tables(reference) if with_rules else None
        hashes = {
            "announcements": _hashes(announcement_files(), DEFAULT_ANNOUNCEMENT_DIR),
            "reference": _hashes(reference.rglob("*.yaml"), reference),
        }
    except (OSError, ValueError) as error:
        _stop(f"The configuration cannot be used: {error}")
    _log_progress()
    try:
        prompts = ReadingPrompts.load()
        done = check_route(input, register, announcement, ref, cfg, prompts, today, tables)
    except ServerUnreachable as error:
        _stop(f"{error}. Finished pages are kept; run the same command again to continue.")
    except (FileNotFoundError, OllamaSetupError, OrientationToolError, RegisterError) as error:
        _stop(str(error))
    info = {
        "announcement_id": announcement.announcement_id,
        "announcement_version": announcement.version,
        "as_of": today.isoformat(),
        "config_hashes": hashes,
        "counts": done.counts,
        "route": route.value,
    }
    rules = announcement.rules if with_rules else ()
    write_run(folder, done.applicants, done.issues, info, ref, rules)
    if with_rules:
        write_workbook(folder / WORKBOOK, done.applicants, done.issues, info, ref, rules)
        write_pages(folder / "applicants", done, announcement, today, ref)
    for name, count in {**done.counts, **done.calls}.items():
        typer.echo(f"{count:>6}  {name}")
    if tables is not None:
        _say_open_tables(tables)
    typer.echo("Run folder written. Its files hold applicant data.")


@app.command()
def inventory(
    route: RouteOpt,
    input: InputOpt,
    register: RegisterOpt,
    out: OutOpt = None,
    as_of: AsOfOpt = None,
    reference: ReferenceOpt = DEFAULT_REFERENCE_DIR,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Stages 0 to 3, without rules: checked values, documents, duplicates, missing items."""
    _run_route(route, input, register, out, as_of, reference, settings, with_rules=False)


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
    as_of: AsOfOpt = None,
    reference: ReferenceOpt = DEFAULT_REFERENCE_DIR,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Stages 0 to 4: read, cross-check and apply the rules. The committee decides."""
    _run_route(route, input, register, out, as_of, reference, settings, with_rules=True)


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
    reference: Annotated[
        Path | None, typer.Option("--reference", help="Reference tables, if kept elsewhere.")
    ] = None,
) -> None:
    """Validate announcement and reference files; list missing reference data."""
    folder = config_dir / "announcements"
    try:
        load_settings(config_dir / "settings.yaml")
        for route in Route:
            if route is Route.ACADEMIC_FACULTY and not _has_file(folder, route):
                typer.echo(f"{route.value}: no criteria supplied yet, so it cannot be screened.")
                continue
            found = load_announcement(route, folder)
            typer.echo(f"{route.value}: {len(found.rules)} rules, {found.announcement_id}")
        load_reference(reference or config_dir / "reference")
        tables = load_tables(reference or config_dir / "reference")
    except (OSError, ValueError) as error:
        _stop(f"The configuration cannot be used: {error}")
    _say_open_tables(tables)
    typer.echo("The configuration is valid.")


@app.command("import-ranking")
def import_ranking(
    workbook: Annotated[Path, typer.Option("--workbook", help="Excel file with the editions.")],
    out: Annotated[Path, typer.Option("--out", help="Folder for one file per edition.")] = (
        DEFAULT_REFERENCE_DIR / "rankings"
    ),
    ranking: Annotated[str, typer.Option("--ranking", help="QS, THE or Shanghai.")] = "QS",
    reference: Annotated[
        Path, typer.Option("--reference", help="Folder with countries.yaml.")
    ] = DEFAULT_REFERENCE_DIR,
) -> None:
    """Turn a ranking workbook into the files that IR-RANK-L and IR-RANK-AP use."""
    if ranking not in ("QS", "THE", "Shanghai"):
        _stop("--ranking must be QS, THE or Shanghai.")
    try:
        found = read_workbook(workbook, ranking, load_reference(reference))
        write_editions(found.editions, out)
    except (OSError, ValueError, InvalidFileException, BadZipFile) as error:
        _stop(f"The workbook cannot be used: {error}")
    for e in found.editions:
        typer.echo(f"{e.ranking} {e.year}: {len(e.institutions)} institutions, {e.size} ranked")
    typer.echo(f"Left out, without a usable rank: {found.left_out}")
    if found.unknown_countries:
        typer.echo(f"Not in countries.yaml, so never matched: {', '.join(found.unknown_countries)}")


def _say_open_tables(tables: RuleTables) -> None:
    for name in missing_tables(tables):
        typer.echo(f"Not supplied yet: {name}, {WHY[name]}. These rules give UNKNOWN.")
    for name in proposed_tables(tables):
        typer.echo(f"Proposed, not approved: {name}, {WHY[name]}. It decides nothing yet.")


def _has_file(folder: Path, route: Route) -> bool:
    data = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in announcement_files(folder)]
    return any(d.get("route") == route.value for d in data)
