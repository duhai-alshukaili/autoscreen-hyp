"""Stages 3 and 4 on every made-up applicant, as if both readers read every page perfectly."""

from datetime import date
from typing import Any

import pytest
import yaml

from autoscreen.announcement import load_announcement
from autoscreen.ingest.dedup import mark_duplicates
from autoscreen.ingest.files import make_source_file
from autoscreen.models import Applicant, RegisterRow, Route
from autoscreen.rules.engine import screen
from autoscreen.rules.tables import RuleTables
from autoscreen.settings import Settings
from autoscreen.verify.applicant import check_applicant
from autoscreen.verify.compare import PageInput
from tests.conftest import APPLICANTS, FIXTURES, REPO_ROOT
from tests.unit.page_values import degree, value
from tests.unit.tables import REFERENCE
from tests.unit.test_compare import reading

LABELS = yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))["applicants"]
EXPECTED = yaml.safe_load((FIXTURES / "expected_screening.yaml").read_text(encoding="utf-8"))
TABLES = RuleTables(exempt_countries=frozenset({"GB", "US", "CA", "IE", "AU", "NZ"}))
TEST_FIELDS = ("name", "overall", "listening", "reading", "writing", "speaking")


def perfect(page: dict[str, Any]) -> dict[str, Any]:
    """What a perfect reader returns for a labelled page."""
    out: dict[str, Any] = {"doc_type": page["page_type"]}
    for name, printed in page["values"].items():
        if name == "degrees":
            out[name] = [
                degree(d["degree_level"], **{k: v for k, v in d.items() if k != "degree_level"})
                for d in printed
            ]
            for d in out[name]:
                if d["gpa"]["raw"]:
                    d["gpa"]["label"] = "Cumulative GPA"
        elif name == "english_test":
            keys = (*TEST_FIELDS, "test_date", "module", "is_ukvi")
            out[name] = {k: value(printed.get(k)) for k in keys}
        elif name in ("equivalency", "employment"):
            out[name] = {k: value(v) for k, v in printed.items()}
        elif isinstance(printed, list):
            wrap = name == "other_id_numbers"
            out[name] = [value(v) for v in printed] if wrap else printed
        else:
            out[name] = value(printed)
    return out


def screened(label: dict[str, Any], cfg: Settings, tables: RuleTables) -> Any:
    return checked_and_screened(label, cfg, tables).screening


def checked_and_screened(label: dict[str, Any], cfg: Settings, tables: RuleTables) -> Any:
    folder = APPLICANTS / label["route"] / label["folder"]
    slots = cfg.ingest.slot_labels
    made = [
        make_source_file(folder / f["file"], APPLICANTS, label["folder"], slots)
        for f in label["files"]
    ]
    pages = {
        source.file_id: [
            PageInput(
                source.file_id,
                "",
                page["page"],
                *(reading(role, perfect(page)) for role in ("first", "second")),
            )
            for page in f["pages"]
        ]
        for source, f in zip(made, label["files"], strict=True)
    }
    files = mark_duplicates(made)
    row = RegisterRow(
        sno=1,
        candidate_name=label["register_name"],
        job_type=label["job_type"],
        specialization="Mathematics",
    )
    applicant = Applicant(
        applicant_id=label["application_number"],
        route=Route(label["route"]),
        folder_name=label["folder"],
        files=files,
        register_row=row,
    )
    announcement = load_announcement(applicant.route, REPO_ROOT / "config" / "announcements")
    canonical = {f.file_id: pages[f.file_id] for f in files if f.duplicate_of is None}
    checked = check_applicant(
        applicant, canonical, announcement.required_documents, REFERENCE, cfg, date(2026, 12, 28)
    )
    return checked.model_copy(update={"screening": screen(checked, announcement, tables)})


def statuses(got: Any) -> dict[str, str]:
    return {r.rule_id: r.status.value for r in got.rule_results if r.status != "NOT_ASSESSED"}


@pytest.mark.parametrize("label", LABELS, ids=[a["application_number"] for a in LABELS])
def test_perfect_readings_give_the_expected_results(label: dict[str, Any], settings: Any) -> None:
    got = screened(label, settings, TABLES)
    want = dict(EXPECTED[label["application_number"]])
    assert got.classification.value == want.pop("class"), got.summary_reason
    assert statuses(got) == want


def linear(country: str, *points: tuple[int, float]) -> dict[str, Any]:
    made = [{"result": r, "gpa_4": g} for r, g in points]
    return {"id": country, "countries": [country], "scale": "%", "points": made, "source": "test"}


def conversions(approved: bool) -> RuleTables:
    """Invented conversion tables, either signed by the committee or only proposed."""
    status: dict[str, Any] = {"status": "PROPOSED"}
    if approved:
        status = {"status": "APPROVED", "approved_by": "Committee", "approved_on": "2026-01-01"}
    by_class = {"id": "GB-C", "countries": ["GB"], "source": "test"}
    pte = {"id": "P", "test": "PTE", "lowest": 10, "highest": 90, "source": "test"}
    return RuleTables.model_validate(
        {
            "exempt_countries": TABLES.exempt_countries,
            "grades": {
                **status,
                "systems": [
                    linear("GB", (50, 2), (60, 3), (100, 4)),
                    linear("AU", (65, 2), (75, 3), (100, 4)),
                    linear("CA", (55, 2), (65, 3), (100, 4)),
                    {**by_class, "classes": {"Upper Second Class Honours": 3.0}},
                ],
            },
            "equivalents": {**status, "equivalents": [{**pte, "scores": {"6.0": 52}}]},
        }
    )


@pytest.mark.parametrize(
    ("number", "rules"),
    [("900104", ["LP-GPA"]), ("900114", ["IR-GPA-L", "IR-ENG-L"]), ("900115", ["LP-GPA"])],
)
def test_only_approved_conversions_decide(number: str, rules: list[str], settings: Any) -> None:
    label = next(a for a in LABELS if a["application_number"] == number)
    got = screened(label, settings, conversions(approved=True))
    assert {statuses(got)[r] for r in rules} == {"PASS"}, got.summary_reason
    if label["route"] == "LECTURER_PREP":
        assert got.classification.value == "ELIGIBLE", got.summary_reason
    want = {k: v for k, v in EXPECTED[number].items() if k != "class"}
    assert statuses(screened(label, settings, conversions(approved=False))) == want
