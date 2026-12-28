from typing import Any

import pytest

from autoscreen.announcement import Requirement
from autoscreen.classify.documents import make_documents
from autoscreen.classify.inventory import build_inventory
from autoscreen.models import DegreeLevel, DocType, Document, InventoryStatus, JobType, SourceFile
from autoscreen.verify.compare import PageInput
from tests.unit.tables import REFERENCE
from tests.unit.test_compare import reading

B, M = DegreeLevel.BACHELOR, DegreeLevel.MASTER
CERT, TRANSCRIPT, IDCARD = "DEGREE_CERTIFICATE", "TRANSCRIPT", "NATIONAL_ID"


def file(n: str = "F1", slot: str | None = None, copy_of: str | None = None) -> SourceFile:
    return SourceFile(
        file_id=n, applicant_folder="x", rel_path=n, sha256=n, size=1, ext="pdf",
        original_name=n, slot_label=slot, duplicate_of=copy_of,
    )  # fmt: skip


def docs(*pages: Any, slot: str | None = None, levels: Any = None) -> list[Document]:
    """Pages as a type, or as (first type, second type). None is a failed reading."""
    made = []
    for n, page in enumerate(pages, start=1):
        a, b = page if isinstance(page, tuple) else (page, page)
        first, second = (
            reading(role, {"doc_type": t} if t else None)
            for role, t in (("first", a), ("second", b))
        )
        made.append(PageInput(file_id="F1", doc_id="", page=n, first=first, second=second))
    high = {("F1", n): frozenset(v) for n, v in (levels or {}).items()}
    return list(make_documents([file(slot=slot)], {"F1": made}, high, REFERENCE.slot_types))


def test_pages_of_one_type_are_one_document_with_its_level() -> None:
    (doc,) = docs(TRANSCRIPT, TRANSCRIPT, levels={1: {B}})
    assert (doc.pages, doc.doc_type, doc.flags) == ((1, 2), DocType.BACHELOR_TRANSCRIPT, ())


def test_equivalency_and_transcript_in_one_file() -> None:
    a, b = docs("EQUIVALENCY", TRANSCRIPT, levels={2: {B}}, slot="Bachelor_Tanscript_")
    assert (a.doc_type, b.doc_type) == (DocType.EQUIVALENCY, DocType.BACHELOR_TRANSCRIPT)
    assert a.flags == b.flags == ("multi_document_file",)


def test_two_levels_in_one_scan_are_two_documents() -> None:
    got = docs(TRANSCRIPT, TRANSCRIPT, levels={1: {B}, 2: {M}})
    assert [d.doc_type for d in got] == [DocType.BACHELOR_TRANSCRIPT, DocType.MASTER_TRANSCRIPT]


def test_without_a_sure_level_the_type_stays_open() -> None:
    assert docs(CERT)[0].doc_type is DocType.DEGREE_CERTIFICATE
    assert docs(CERT)[0].flags == ("level_unconfirmed",)
    assert docs(CERT, levels={1: {B, M}})[0].doc_type is DocType.DEGREE_CERTIFICATE


@pytest.mark.parametrize(
    ("types", "want"),
    [
        ((IDCARD, "UNKNOWN"), DocType.NATIONAL_ID),
        (("UNKNOWN", IDCARD), DocType.NATIONAL_ID),
        ((IDCARD, None), DocType.NATIONAL_ID),
        ((None, None), DocType.UNKNOWN),
    ],
)
def test_types_that_are_not_confirmed(types: Any, want: DocType) -> None:
    (doc,) = docs(types)
    assert doc.doc_type is want
    assert ("type_unconfirmed" in doc.flags) is (types != (None, None))


def test_icdl_in_the_ielts_slot_is_misfiled() -> None:
    (doc,) = docs("OTHER_CERT", slot="IELTS")
    assert (doc.doc_type, doc.flags) == (DocType.OTHER_CERT, ("misfiled",))
    assert docs("IELTS_TRF", slot="IELTS")[0].flags == ()
    assert docs("UNKNOWN", slot="IELTS")[0].flags == ()  # not known to be misfiled


def test_copy_and_unreadable_file_are_listed() -> None:
    page = PageInput("F1", "", 1, *(reading(r, {"doc_type": IDCARD}) for r in ("first", "second")))
    got = make_documents([file(), file("F2", copy_of="F1"), file("F3")], {"F1": [page]}, {}, {})
    assert [(d.file_id, d.doc_type, d.flags) for d in got] == [
        ("F1", DocType.NATIONAL_ID, ()),
        ("F2", DocType.NATIONAL_ID, ("duplicate",)),
        ("F3", DocType.UNREADABLE, ()),
    ]


# --- checklist --------------------------------------------------------------

PRESENT, MISSING, UNSURE, TWICE = InventoryStatus
NEEDS = (
    Requirement(name="id", any_of=(DocType.NATIONAL_ID,)),
    Requirement(name="cert", any_of=(DocType.BACHELOR_CERT, DocType.GRADUATION_LETTER)),
    Requirement(
        name="phd", any_of=(DocType.PHD_CERT,), job_types=(JobType.ASSISTANT_PROFESSOR,),
        accept_equivalency=True,
    ),
)  # fmt: skip


def doc(n: int, kind: str, *flags: str, level: DegreeLevel | None = None) -> Document:
    return Document(
        doc_id=f"F{n}#", file_id=f"F{n}", pages=(1,), doc_type=DocType(kind), flags=flags,
        degree_level=level,
    )  # fmt: skip


def status(*found: Document, job: JobType | None = JobType.LECTURER) -> dict[str, InventoryStatus]:
    return build_inventory("A1", job, found, NEEDS).required


def test_present_missing_duplicate() -> None:
    assert status(doc(1, IDCARD)) == {"id": PRESENT, "cert": MISSING}
    assert status(doc(1, IDCARD), doc(2, IDCARD, "duplicate"))["id"] is TWICE
    both = (doc(1, "BACHELOR_CERT"), doc(2, "GRADUATION_LETTER"))
    assert status(*both)["cert"] is PRESENT


def test_uncertain_documents_are_low_not_missing() -> None:
    assert status(doc(1, IDCARD, "type_unconfirmed"))["id"] is UNSURE
    assert status(doc(1, CERT, "level_unconfirmed"))["cert"] is UNSURE
    assert status(doc(1, "MASTER_CERT"))["cert"] is MISSING


def test_job_type_scope_and_equivalency() -> None:
    assert "phd" in status(job=None) and "phd" not in status()
    professor = JobType.ASSISTANT_PROFESSOR
    assert status(doc(1, "EQUIVALENCY", level=DegreeLevel.PHD), job=professor)["phd"] is PRESENT
    assert status(doc(1, "EQUIVALENCY", level=B), job=professor)["phd"] is MISSING


def test_extras_unknowns_and_issues() -> None:
    found = [
        doc(1, "CV"),
        doc(2, "UNKNOWN"),
        doc(3, "UNREADABLE"),
        doc(4, "OTHER_CERT", "misfiled"),
    ]
    got = build_inventory("A1", JobType.LECTURER, found, NEEDS)
    assert (got.extras, got.unknowns) == (("F1#", "F4#"), ("F2#", "F3#"))
    codes = [i.code for i in got.issues]
    assert codes == ["missing_document", "missing_document", "misfiled"]
    assert "could not be identified" in got.issues[0].message
