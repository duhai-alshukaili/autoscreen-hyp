# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Score the marked CSV files from check_ollama.py.

    uv run tools/score_trial.py trials/trial.csv [more.csv ...]

How to fill the "correct (y/n)" column:
    value shown and right        y
    value shown and wrong        n
    blank, but printed on page   n
    blank, and not on the page   leave empty

Prints counts only, never values.
"""

import argparse
import csv
import io
import sys
import unicodedata
from itertools import combinations
from pathlib import Path

# Fields an eligibility rule depends on. Names and page type are left out.
DECIDING = {
    "civil_id_number", "date_of_birth", "nationality", "degree_title", "major", "institution",
    "award_or_graduation_date", "cumulative_gpa", "gpa_scale", "degree_classification",
    "english_test_name", "english_test_overall", "english_test_date",
}
YES, NO = {"y", "yes"}, {"n", "no"}


def load(path: Path) -> list[dict]:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1256", errors="replace")  # Excel's older Arabic CSV format
    header = text.splitlines()[0] if text.strip() else ""
    delimiter = max(",;\t", key=header.count)
    rows = list(csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter))
    if not rows or not {"file", "page", "model", "field", "value", "correct (y/n)"} <= set(rows[0]):
        sys.exit(f"{path} does not look like a file from check_ollama.py")
    return rows


def normal(value: str) -> str:
    """Ignore case, spacing and digit script, so ٣.٣٦ equals 3.36."""
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in value if not c.isspace())


def outcome(value: str, mark: str) -> str:
    if value:
        return "right" if mark in YES else "wrong" if mark in NO else "unmarked"
    return "missed" if mark in NO else "absent"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()

    readers: dict[str, dict[tuple, tuple[str, str]]] = {}
    failed: dict[str, int] = {}
    for path in args.files:
        for row in load(path):
            model, field = row["model"], row["field"]
            readers.setdefault(model, {})
            if field == "ERROR":
                failed[model] = failed.get(model, 0) + 1
            elif field in DECIDING:
                value = (row["value"] or "").strip()
                mark = (row["correct (y/n)"] or "").strip().casefold()
                readers[model][(row["file"], row["page"], field)] = (value, outcome(value, mark))

    print("Each reader alone (deciding fields only)\n")
    print(f"{'right':>7}{'wrong':>7}{'missed':>8}{'unmarked':>10}{'failed pages':>14}  reader")
    for model, cells in sorted(readers.items()):
        count = [sum(1 for _, o in cells.values() if o == name) for name in ("right", "wrong", "missed", "unmarked")]
        print(f"{count[0]:>7}{count[1]:>7}{count[2]:>8}{count[3]:>10}{failed.get(model, 0):>14}  {model}")

    pairs = [(a, b) for a, b in combinations(sorted(readers), 2) if (" > " in a) != (" > " in b)]
    if not pairs:
        print("\nNo OCR route and vision model to pair. Include results from both to compare them.")
        return 0
    print("\nOCR route and vision model together\n")
    print(f"{'agreed, right':>14}{'AGREED, WRONG':>15}{'to review':>11}{'unmarked':>10}  pair")
    shared_any, inconsistent = False, 0
    for a, b in pairs:
        right = wrong = review = unmarked = 0
        for key in readers[a].keys() & readers[b].keys():
            (value_a, out_a), (value_b, out_b) = readers[a][key], readers[b][key]
            shared_any = True
            if value_a and value_b and normal(value_a) == normal(value_b):
                marks = {out_a, out_b} - {"unmarked"}  # one mark is enough when the values are the same
                inconsistent += len(marks) == 2
                if not marks:
                    unmarked += 1
                elif "wrong" in marks:
                    wrong += 1
                else:
                    right += 1
            elif value_a or value_b or "missed" in (out_a, out_b):
                review += 1
        ocr, vision = (a, b) if " > " in a else (b, a)
        print(f"{right:>14}{wrong:>15}{review:>11}{unmarked:>10}  {ocr}  +  {vision}")
    if not shared_any:
        print("\nThe two routes have no pages in common. Run both on the same files, with the same paths.")
    if inconsistent:
        print(f"\n{inconsistent} time(s), the same value was marked right for one reader and wrong for the other."
              "\nThese are counted as wrong. Please check the marks.")
    print("\nPrefer the pair with the fewest AGREED, WRONG. Nothing later in AutoScreen would catch those.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
