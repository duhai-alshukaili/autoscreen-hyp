"""AutoScreen command-line interface.

Commands for stages not yet implemented are stubs. Console output shows progress
and counts only, never personal data.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from pathlib import Path
from typing import Annotated

import typer

from autoscreen.announcement import AnnouncementError, find_announcement
from autoscreen.classify.lexicon import load_lexicon
from autoscreen.classify.listing import format_rows, unknown_rows
from autoscreen.classify.pipeline import run_stage1
from autoscreen.ingest.pipeline import Stage0Stats, run_stage0
from autoscreen.ingest.register import RegisterError
from autoscreen.models import DocType, IngestResult, Route, Stage1Result
from autoscreen.ocr.engine import OcrLanguageError
from autoscreen.settings import DEFAULT_SETTINGS_PATH, load_settings

app = typer.Typer(
    name="autoscreen",
    help="Deterministic decision support for screening UTAS academic applicants. "
    "The committee makes every final decision.",
    no_args_is_help=True,
    add_completion=False,
)

NOT_IMPLEMENTED_EXIT = 2

RouteOpt = Annotated[Route, typer.Option("--route", help="Recruitment route to screen.")]
InputOpt = Annotated[
    Path, typer.Option("--input", help="Root folder with one subfolder per route.")
]
RegisterOpt = Annotated[Path, typer.Option("--register", help="Applicant register (xlsx).")]
OutOpt = Annotated[
    Path | None, typer.Option("--out", help="Run folder (default runs/<timestamp>_<route>/).")
]
SettingsOpt = Annotated[Path, typer.Option("--settings", help="Settings YAML.")]


def _not_implemented(stage: str) -> None:
    typer.echo(f"not implemented ({stage})", err=True)
    raise typer.Exit(code=NOT_IMPLEMENTED_EXIT)


# Console report: (label, count key) in display order. Counts only, never personal data.
INVENTORY_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Files",
        [
            ("Applicant folders", "applicant_folders"),
            ("Files", "files"),
            ("Canonical files", "canonical_files"),
            ("Duplicates (same applicant)", "duplicates"),
            ("Shared with another applicant", "shared_files"),
            ("Unparsed file names", "unparsed_names"),
            ("Unknown slot labels", "unknown_slot_labels"),
            ("Extension/format mismatches", "format_mismatches"),
            ("Unreadable files", "unreadable_files"),
            ("Unsupported formats", "unsupported_files"),
            ("Truncated files", "truncated_files"),
            ("Skipped non-applicant files", "skipped_files"),
        ],
    ),
    (
        "Register",
        [
            ("Folders linked", "register_linked"),
            ("No match", "register_no_match"),
            ("Ambiguous", "register_ambiguous"),
            ("Route mismatch", "register_route_mismatch"),
            ("Rows without folder", "register_rows_without_folder"),
            ("Rows linked twice", "register_rows_linked_twice"),
        ],
    ),
    (
        "Pages",
        [
            ("Pages", "pages"),
            ("Text-layer pages", "pages_text_layer"),
            ("OCR pages", "pages_ocr"),
            ("Low-quality OCR pages", "pages_low_quality"),
            ("Pages with no text", "pages_no_text"),
            ("Rotated pages", "pages_rotated"),
            ("Orientation not detected", "pages_osd_failed"),
        ],
    ),
]


def _print_counts(stats: Stage0Stats, seconds: float) -> None:
    for title, rows in INVENTORY_SECTIONS:
        typer.echo(title)
        for label, key in rows:
            typer.echo(f"  {label:<32}{stats.counts.get(key, 0):>6}")
    typer.echo("OCR cache")
    typer.echo(f"  {'Hits':<32}{stats.cache_hits:>6}")
    typer.echo(f"  {'Misses':<32}{stats.cache_misses:>6}")
    typer.echo(f"Elapsed: {seconds:.1f} s")


def _print_stage1(res: Stage1Result) -> None:
    """Counts only: documents by detected type, document flags, checklist statuses."""
    by_type = Counter(d.doc_type for d in res.documents)
    typer.echo("Documents by detected type")
    for t in DocType:
        if by_type[t]:
            typer.echo(f"  {t.value:<32}{by_type[t]:>6}")
    flags = Counter(f for d in res.documents for f in d.flags)
    typer.echo("Document flags")
    for flag in sorted(flags):
        typer.echo(f"  {flag:<32}{flags[flag]:>6}")
    statuses = Counter(s.value for i in res.inventories for s in i.required.values())
    typer.echo(f"Checklist ({res.announcement_id or 'no announcement'})")
    for status in sorted(statuses):
        typer.echo(f"  {status:<32}{statuses[status]:>6}")
    typer.echo(f"  {'UNKNOWN pages':<32}{sum(p.doc_type == DocType.UNKNOWN for p in res.pages):>6}")


@app.command()
def inventory(
    route: RouteOpt,
    input: InputOpt,
    register: RegisterOpt,
    out: OutOpt = None,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Stages 0 and 1 only: list documents, types, duplicates, misfiles, missing items."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    cfg = load_settings(settings)
    outputs = ("ingest.json", "classification.json")
    if out is not None:
        for name in outputs:
            if (out / name).exists():
                typer.echo(f"refusing to overwrite {out / name}", err=True)
                raise typer.Exit(code=1)
    start = time.monotonic()
    try:
        lexicon = load_lexicon(Path(cfg.paths.doc_type_lexicon))
        announcement = find_announcement(route, Path(cfg.paths.announcements_dir))
        run = run_stage0(input, route, register, cfg, Path(cfg.paths.cache_dir))
    except (OcrLanguageError, RegisterError, AnnouncementError, FileNotFoundError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    stage1 = run_stage1(run.result, announcement, lexicon, cfg)
    _print_counts(run.stats, time.monotonic() - start)
    _print_stage1(stage1)
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        for name, model in zip(outputs, (run.result, stage1), strict=True):
            (out / name).write_text(model.to_json() + "\n", encoding="utf-8")
            typer.echo(f"Wrote {out / name}")


@app.command()
def unknowns(
    run: Annotated[Path, typer.Option("--run", help="Run folder written by `inventory --out`.")],
    include_unreadable: Annotated[
        bool,
        typer.Option(
            "--include-unreadable/--no-unreadable",
            help="Also list files Stage 0 could not read.",
        ),
    ] = True,
    file_names: Annotated[
        bool,
        typer.Option(
            "--file-names",
            help="Also show original upload names. They may contain applicant names: "
            "do not share this output.",
        ),
    ] = False,
) -> None:
    """List documents Stage 1 could not type, with their top two candidate types.

    Reads classification.json (and ingest.json for --file-names); runs no OCR.
    """
    cls_path, ingest_path = run / "classification.json", run / "ingest.json"
    if not cls_path.exists():
        typer.echo(f"error: {cls_path} not found; run `autoscreen inventory --out` first", err=True)
        raise typer.Exit(code=1)
    stage1 = Stage1Result.model_validate_json(cls_path.read_text(encoding="utf-8"))
    ingest = None
    if file_names:
        if not ingest_path.exists():
            typer.echo(f"error: {ingest_path} not found", err=True)
            raise typer.Exit(code=1)
        ingest = IngestResult.model_validate_json(ingest_path.read_text(encoding="utf-8"))
    typer.echo(format_rows(unknown_rows(stage1, ingest, include_unreadable)))


@app.command()
def screen(
    route: RouteOpt,
    input: InputOpt,
    register: RegisterOpt,
    out: OutOpt = None,
    settings: SettingsOpt = DEFAULT_SETTINGS_PATH,
) -> None:
    """Full pipeline: ingest, classify, extract, apply rules, report."""
    _not_implemented("Stages 0-4")


@app.command("import-review")
def import_review(
    run: Annotated[Path, typer.Option("--run", help="Run folder.")],
    workbook: Annotated[Path, typer.Option("--workbook", help="Committee-reviewed xlsx.")],
) -> None:
    """Record committee decisions from a reviewed workbook into review.json."""
    _not_implemented("Stage 4")


@app.command()
def evaluate(
    run: Annotated[Path, typer.Option("--run", help="Run folder.")],
    truth: Annotated[Path, typer.Option("--truth", help="Ground-truth CSV.")],
) -> None:
    """Score a run against ground truth."""
    _not_implemented("Stage 4")


@app.command("check-config")
def check_config(
    config_dir: Annotated[Path, typer.Option("--config-dir", help="Config folder.")] = Path(
        "config"
    ),
) -> None:
    """Validate announcement and reference files; list missing reference data."""
    _not_implemented("Stage 4")
