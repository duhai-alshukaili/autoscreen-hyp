"""Stage 0 orchestration: walk, register files, deduplicate, link, render pages.

Spec: docs/specs/00-pages-and-images.md. All file I/O for Stage 0 happens here or in the
modules it calls; the result is an IngestResult that later stages consume.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from autoscreen.ingest.dedup import mark_duplicates, shared_across_applicants
from autoscreen.ingest.files import make_source_file
from autoscreen.ingest.names import normalize_folder_name
from autoscreen.ingest.pages import FileRender, render_file
from autoscreen.ingest.register import link_folders, read_register
from autoscreen.ingest.walk import walk_route
from autoscreen.models import (
    Applicant,
    IngestResult,
    Issue,
    PageImage,
    RegisterRow,
    Route,
    Severity,
    SourceFile,
)
from autoscreen.settings import Settings

log = logging.getLogger(__name__)

STAGE = 0

# File flag -> (issue code, severity, message template). Templates use only file ids and
# original file names, never applicant names.
FILE_FLAG_ISSUES: dict[str, tuple[str, Severity, str]] = {
    "filename_unparsed": (
        "filename_unparsed",
        Severity.WARN,
        "File name does not follow the portal pattern; kept as '{name}'.",
    ),
    "unknown_slot_label": (
        "unknown_slot_label",
        Severity.WARN,
        "Unknown upload slot label '{slot}'.",
    ),
    "format_mismatch": (
        "format_mismatch",
        Severity.WARN,
        "Extension .{ext} but the content is {real}.",
    ),
    "unknown_format": ("unknown_format", Severity.WARN, "File content format not recognized."),
    "unreadable": ("unreadable_file", Severity.WARN, "File is corrupt or cannot be read."),
    "encrypted": ("encrypted_file", Severity.WARN, "PDF is password-protected."),
    "unsupported_format": (
        "unsupported_format",
        Severity.WARN,
        "File type is not PDF, JPEG or PNG; no page can be read.",
    ),
    "truncated": (
        "truncated",
        Severity.WARN,
        "Only the first {limit} of {pages} pages were read (max_pages_per_file).",
    ),
    "pdf_repaired": ("pdf_repaired", Severity.WARN, "PDF was damaged; content may be missing."),
    "page_error": ("page_error", Severity.WARN, "Page(s) {failed} could not be rendered."),
}
PAGE_FLAG_ISSUES: dict[str, tuple[str, Severity, str]] = {
    "low_resolution": (
        "low_resolution_pages",
        Severity.INFO,
        "Small source picture on page(s) {pages}; enlarged for reading.",
    ),
    "orientation_unsure": (
        "orientation_unsure_pages",
        Severity.WARN,
        "Orientation not certain on page(s) {pages}; left as scanned.",
    ),
}


@dataclass(frozen=True)
class Stage0Stats:
    """Counts for the console. Not part of IngestResult: cache counts differ between runs."""

    counts: dict[str, int] = field(default_factory=dict)
    cache_hits: int = 0
    cache_misses: int = 0


@dataclass(frozen=True)
class IngestRun:
    result: IngestResult
    stats: Stage0Stats


def _issue(applicant_id: str | None, code: str, severity: Severity, message: str) -> Issue:
    return Issue(
        applicant_id=applicant_id, stage=STAGE, code=code, message=message, severity=severity
    )


def _applicant_id(folder: str, files: list[SourceFile]) -> tuple[str, Issue | None]:
    numbers = sorted({f.application_number for f in files if f.application_number})
    if len(numbers) == 1:
        return numbers[0], None
    fallback = f"folder:{normalize_folder_name(folder)}"
    if not numbers:
        return fallback, _issue(
            fallback,
            "no_application_number",
            Severity.BLOCK,
            "No file name in this folder gives an application number.",
        )
    return fallback, _issue(
        fallback,
        "conflicting_application_numbers",
        Severity.BLOCK,
        f"File names give different application numbers: {', '.join(numbers)}.",
    )


def run_stage0(
    input_root: Path,
    route: Route,
    register_path: Path,
    settings: Settings,
    cache_root: Path,
) -> IngestRun:
    counts: Counter[str] = Counter()

    # 0.1 Walk and register files
    walk = walk_route(input_root, route, settings.ingest.skip_patterns)
    counts["skipped_files"] = len(walk.skipped)
    folder_files: dict[str, list[SourceFile]] = {}
    for entry in walk.folders:
        folder_files[entry.folder_name] = [
            make_source_file(p, input_root, entry.folder_name, settings.ingest.slot_labels)
            for p in entry.files
        ]

    # Applicant ids, then 0.2 dedup within each applicant
    ids: dict[str, str] = {}
    issues: dict[str, list[Issue]] = {}
    files_by_folder: dict[str, tuple[SourceFile, ...]] = {}
    for folder, files in folder_files.items():
        aid, problem = _applicant_id(folder, files)
        ids[folder] = aid
        issues[folder] = [problem] if problem else []
        files_by_folder[folder] = mark_duplicates(files)

    for folder, aid in ids.items():
        if sum(other == aid for other in ids.values()) > 1:
            issues[folder].append(
                _issue(
                    aid,
                    "application_number_shared",
                    Severity.BLOCK,
                    f"More than one folder uses application number {aid}.",
                )
            )

    # Keyed by folder, not by application number, which two folders may share.
    for sha, owners in shared_across_applicants(files_by_folder).items():
        for folder, aid in ids.items():
            if folder in owners:
                others = ", ".join(ids[o] for o in owners if o != folder)
                issues[folder].append(
                    _issue(
                        aid,
                        "shared_file_across_applicants",
                        Severity.BLOCK,
                        f"A file here (sha256 {sha[:12]}) is also in applicant(s) {others}.",
                    )
                )
                counts["shared_files"] += 1

    # 0.3 Link folders to the register
    rows = read_register(register_path)
    links = link_folders(list(folder_files), rows, settings.linking.name_match_min, route)
    run_issues: list[Issue] = []
    for orphan in links.rows_without_folder:
        run_issues.append(
            _issue(
                None,
                "register_row_without_folder",
                Severity.WARN,
                f"Register row Sno {orphan.sno} ({route.value}) has no applicant folder.",
            )
        )
    for folder, fl in links.links.items():
        aid, lr = ids[folder], fl.link
        if lr.status == "no_match":
            issues[folder].append(
                _issue(
                    aid,
                    "register_no_match",
                    Severity.BLOCK,
                    f"Folder matches no register row (best score {lr.score}).",
                )
            )
        elif lr.status == "ambiguous":
            cands = ", ".join(f"Sno {s} ({sc})" for s, sc in lr.candidates)
            issues[folder].append(
                _issue(
                    aid,
                    "register_ambiguous",
                    Severity.BLOCK,
                    f"Folder matches several register rows: {cands}.",
                )
            )
        elif lr.row is not None:
            if fl.route_mismatch:
                issues[folder].append(
                    _issue(
                        aid,
                        "register_route_mismatch",
                        Severity.BLOCK,
                        f"Register Program Code '{lr.row.program_code}' differs from route "
                        f"folder '{route.value}'.",
                    )
                )
            if lr.row.job_type is None:
                issues[folder].append(
                    _issue(
                        aid,
                        "register_job_type_unknown",
                        Severity.WARN,
                        "Register JobType is empty or not recognized.",
                    )
                )
    for sno, folders in links.rows_linked_twice.items():
        for folder in folders:
            issues[folder].append(
                _issue(
                    ids[folder],
                    "register_row_linked_twice",
                    Severity.BLOCK,
                    f"Register row Sno {sno} matches {len(folders)} applicant folders.",
                )
            )

    # 0.4 to 0.6 Render canonical files
    pages: dict[str, tuple[PageImage, ...]] = {}
    hits = misses = 0
    applicants: list[tuple[tuple[int, str], Applicant]] = []
    for n, entry in enumerate(walk.folders, start=1):
        folder, aid = entry.folder_name, ids[entry.folder_name]
        log.info("applicant folder %d/%d: %d files", n, len(walk.folders), len(entry.files))
        paths = {input_root / f.rel_path: f for f in files_by_folder[folder]}
        final_files: list[SourceFile] = []
        for path, sf in sorted(paths.items(), key=lambda t: t[1].rel_path):
            new_flags = list(sf.flags)
            done = FileRender()
            if sf.duplicate_of is not None:
                issues[folder].append(
                    _issue(
                        aid,
                        "duplicate_file",
                        Severity.INFO,
                        f"File {sf.file_id} ('{sf.original_name}', slot {sf.slot_label}) is an "
                        f"exact copy of {sf.duplicate_of}.",
                    )
                )
            else:
                done = render_file(sf, path, settings, cache_root)
                hits, misses = hits + done.cache_hits, misses + done.cache_misses
                new_flags += list(done.flags)
                if done.pages:
                    pages[sf.file_id] = done.pages
                issues[folder] += _page_issues(aid, sf, done.pages)
                if "truncated" in done.flags:
                    counts["truncated_files"] += 1
            sf = sf.model_copy(update={"flags": tuple(sorted(set(new_flags)))})
            issues[folder] += _file_issues(aid, sf, settings, done)
            final_files.append(sf)

        fl = links.links[folder]
        row: RegisterRow | None = fl.link.row
        applicant = Applicant(
            applicant_id=aid,
            route=route,
            folder_name=normalize_folder_name(folder),
            register_row=row,
            files=tuple(final_files),
            link_score=fl.link.score,
            issues=tuple(issues[folder]),
        )
        sort_key = (row.sno if row else 10**9, applicant.folder_name)
        applicants.append((sort_key, applicant))

    result = IngestResult(
        route=route,
        applicants=tuple(a for _, a in sorted(applicants, key=lambda t: t[0])),
        pages=dict(sorted(pages.items())),
        skipped_files=walk.skipped,
        register_rows_without_folder=links.rows_without_folder,
        issues=tuple(run_issues),
    )
    return IngestRun(result, Stage0Stats(_summarize(result, counts), hits, misses))


def _file_issues(aid: str, sf: SourceFile, settings: Settings, done: FileRender) -> list[Issue]:
    out = []
    for flag in sf.flags:
        if flag not in FILE_FLAG_ISSUES:
            continue
        code, sev, template = FILE_FLAG_ISSUES[flag]
        msg = template.format(
            name=sf.original_name,
            slot=sf.slot_label,
            ext=sf.ext,
            real=sf.real_format,
            limit=settings.pages.max_pages_per_file,
            pages=done.page_count,
            failed=", ".join(map(str, done.failed_pages)),
        )
        out.append(_issue(aid, code, sev, f"{sf.file_id}: {msg}"))
    return out


def _page_issues(aid: str, sf: SourceFile, pages: tuple[PageImage, ...]) -> list[Issue]:
    out = []
    for flag, (code, sev, template) in PAGE_FLAG_ISSUES.items():
        hit = [str(p.page) for p in pages if flag in p.flags]
        if hit:
            out.append(
                _issue(aid, code, sev, f"{sf.file_id}: {template.format(pages=', '.join(hit))}")
            )
    return out


def _summarize(result: IngestResult, counts: Counter[str]) -> dict[str, int]:
    files = [f for a in result.applicants for f in a.files]
    all_pages = [p for ps in result.pages.values() for p in ps]
    codes = Counter(i.code for a in result.applicants for i in a.issues)
    c = dict(counts)
    c.update(
        applicant_folders=len(result.applicants),
        files=len(files),
        canonical_files=sum(1 for f in files if f.duplicate_of is None),
        duplicates=sum(1 for f in files if f.duplicate_of is not None),
        unparsed_names=sum(1 for f in files if "filename_unparsed" in f.flags),
        unknown_slot_labels=sum(1 for f in files if "unknown_slot_label" in f.flags),
        format_mismatches=sum(1 for f in files if "format_mismatch" in f.flags),
        unreadable_files=sum(1 for f in files if "unreadable" in f.flags),
        unsupported_files=sum(1 for f in files if "unsupported_format" in f.flags),
        register_linked=sum(1 for a in result.applicants if a.register_row is not None),
        register_no_match=codes["register_no_match"],
        register_ambiguous=codes["register_ambiguous"],
        register_route_mismatch=codes["register_route_mismatch"],
        register_rows_without_folder=len(result.register_rows_without_folder),
        register_rows_linked_twice=codes["register_row_linked_twice"],
        pages=len(all_pages),
        pages_text_layer=sum(1 for p in all_pages if p.text_layer),
        pages_low_resolution=sum(1 for p in all_pages if "low_resolution" in p.flags),
        pages_turned=sum(1 for p in all_pages if p.rotation),
        pages_orientation_unsure=sum(1 for p in all_pages if "orientation_unsure" in p.flags),
    )
    c.setdefault("shared_files", 0)
    c.setdefault("truncated_files", 0)
    return c
