"""Write labels.yaml as a truth file for ``autoscreen evaluate``, with the trials' field names.

uv run python tests/fixtures/make_truth.py truth.csv
"""

import csv
import sys
from pathlib import Path
from typing import Any

import yaml

LABELS = Path(__file__).resolve().parent / "labels.yaml"
PERSON = ("holder_name_en", "holder_name_ar", "civil_id_number", "date_of_birth", "nationality")
DEGREE = {
    "degree_title": "degree_title",
    "major": "major",
    "institution": "institution",
    "award_date": "award_or_graduation_date",
    "gpa": "cumulative_gpa",
    "gpa_scale": "gpa_scale",
    "classification": "degree_classification",
}
ENGLISH = {
    "name": "english_test_name",
    "overall": "english_test_overall",
    "test_date": "english_test_date",
}
LEVELS = ("BACHELOR", "MASTER", "PHD")
Record = tuple[str, int, str, str, str]


def truth_rows() -> list[Record]:
    """The highest degree on each page, as in the trials. A blank value is not printed there."""
    labels: dict[str, Any] = yaml.safe_load(LABELS.read_text(encoding="utf-8"))
    out: list[Record] = []
    for applicant in labels["applicants"]:
        for file in applicant["files"]:
            for page in file.get("pages", []):
                values = page["values"]
                degrees = values.get("degrees", [])
                top = max(degrees, key=lambda d: LEVELS.index(d["degree_level"]), default={})
                test = values.get("english_test") or {}
                flat = {
                    "doc_type": page["page_type"],
                    **{f: values.get(f) for f in PERSON},
                    **{flat: top.get(f) for f, flat in DEGREE.items()},
                    **{flat: test.get(f) for f, flat in ENGLISH.items()},
                }
                also = {DEGREE.get(f, f): v for f, v in page.get("also_printed", {}).items()}
                for field, value in flat.items():
                    others = also.get(field, [])
                    assert len(others) <= 1, "the truth file holds one other form"
                    out.append((file["file"], page["page"], field, value or "", "".join(others)))
    return out


def main(path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(("file", "page", "field", "correct_value", "also_correct"))
        writer.writerows(truth_rows())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
