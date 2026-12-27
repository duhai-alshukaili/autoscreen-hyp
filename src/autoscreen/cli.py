"""AutoScreen command-line interface.

Commands whose stages are not built yet are stubs. Console output shows progress and counts only,
never personal data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, NoReturn

import typer

from autoscreen.models import Route
from autoscreen.settings import DEFAULT_SETTINGS_PATH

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


@app.command()
def inventory(
    route: RouteOpt,
    input: InputOpt,
    register: RegisterOpt,
    out: OutOpt = None,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Stages 0 to 3, without rules: documents, types, duplicates, misfiles, missing items."""
    _not_implemented(4)


@app.command()
def read(
    input: InputOpt,
    out: Annotated[Path, typer.Option("--out", help="Readings CSV to write.")],
    arabic_field_reader: Annotated[
        str | None,
        typer.Option("--arabic-field-reader", help="Model that picks fields on Arabic pages."),
    ] = None,
    only_arabic: Annotated[
        bool, typer.Option("--only-arabic", help="Read only pages that take the Arabic route.")
    ] = False,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Stages 0 to 2 only: write both readings of every page to a CSV."""
    _not_implemented(3)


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
    """Score a run or a readings file against reference values."""
    _not_implemented(3)


@app.command("check-config")
def check_config(
    config_dir: Annotated[Path, typer.Option("--config-dir", help="Config folder.")] = Path(
        "config"
    ),
) -> None:
    """Validate announcement and reference files; list missing reference data."""
    _not_implemented(5)
