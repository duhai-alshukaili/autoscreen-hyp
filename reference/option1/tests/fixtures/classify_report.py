"""Stage 1 report on the synthetic fixtures: confusion matrices and every UNKNOWN page.

Usage:  uv run python -m tests.fixtures.classify_report [CACHE_DIR]

Synthetic data only. CACHE_DIR defaults to a temporary folder (OCR then runs from scratch).
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from autoscreen.classify.evaluate import confusion_matrix, format_matrix
from autoscreen.models import DocType
from autoscreen.settings import load_settings
from tests.conftest import REPO_ROOT
from tests.stage1_eval import ROUTES, doc_pairs, page_pairs, run_route


def main() -> None:
    settings = load_settings(REPO_ROOT / "config/settings.yaml")
    cache = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    pages, docs, unknown = [], [], []
    for route in ROUTES:
        run = run_route(route, settings, cache)
        pages += [(p.label, p.detected) for p in page_pairs(run, route) if p.detected != "-"]
        docs += [(p.label, p.detected) for p in doc_pairs(run, route)]
        names = {f.file_id: f.rel_path for a in run.ingest.applicants for f in a.files}
        for pc in run.stage1.pages:
            if pc.doc_type == DocType.UNKNOWN:
                unknown.append((names[pc.file_id], pc.page, pc.candidates[:2]))
        for d in run.stage1.documents:
            if d.doc_type == DocType.UNKNOWN and "slot_conflict" in d.flags:
                unknown.append(
                    (names[d.file_id] + " [slot_conflict]", d.pages[0], d.candidates[:2])
                )
    print("Page level (labelled pages with text; duplicates and unreadable files excluded)")
    print(format_matrix(confusion_matrix(pages)))
    print()
    print("Document level (labelled segments)")
    print(format_matrix(confusion_matrix(docs)))
    print()
    print(f"UNKNOWN pages: {len(unknown)}")
    for path, page, cands in unknown:
        top = ", ".join(f"{c.doc_type.value} {c.score:g}" for c in cands) or "no candidates"
        print(f"  {path} p{page}: {top}")


if __name__ == "__main__":
    main()
