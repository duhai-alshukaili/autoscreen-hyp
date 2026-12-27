import pytest

from autoscreen.announcement import Requirement
from autoscreen.classify.inventory import build_inventory
from autoscreen.models import DocType, Document, InventoryStatus, JobType

P, M, LOW, DUP = (
    InventoryStatus.PRESENT,
    InventoryStatus.MISSING,
    InventoryStatus.PRESENT_LOW_CONFIDENCE,
    InventoryStatus.DUPLICATE,
)
MIN = 0.5

REQS = (
    Requirement(name="national_id", any_of=(DocType.NATIONAL_ID,)),
    Requirement(name="bachelor_certificate",
                any_of=(DocType.BACHELOR_CERT, DocType.GRADUATION_LETTER)),
    Requirement(name="phd_certificate", any_of=(DocType.PHD_CERT,),
                job_types=(JobType.ASSISTANT_PROFESSOR,)),
)  # fmt: skip


def doc(n: int, t: DocType, conf: float = 0.9, flags: tuple[str, ...] = ()) -> Document:
    return Document(
        doc_id=f"F{n}#p1-1",
        applicant_id="A1",
        file_id=f"F{n}",
        pages=(1,) if t != DocType.UNREADABLE else (),
        doc_type=t,
        confidence=conf,
        flags=flags,
    )


def inv(docs: list[Document], job: JobType | None = JobType.LECTURER):  # type: ignore[no-untyped-def]
    return build_inventory("A1", job, docs, REQS, MIN)


def test_present_missing_and_job_type_scope() -> None:
    i = inv([doc(1, DocType.NATIONAL_ID)])
    assert i.required == {"national_id": P, "bachelor_certificate": M}
    codes = [x.code for x in i.issues]
    assert codes == ["missing_document"]


def test_scoped_requirement_applies_to_its_job_type_and_when_unknown() -> None:
    assert "phd_certificate" in inv([], JobType.ASSISTANT_PROFESSOR).required
    assert "phd_certificate" in inv([], None).required


def test_low_confidence() -> None:
    i = inv([doc(1, DocType.NATIONAL_ID, conf=MIN - 0.01)])
    assert i.required["national_id"] == LOW
    i = inv([doc(1, DocType.NATIONAL_ID, conf=MIN)])
    assert i.required["national_id"] == P  # exactly at the threshold counts as confident


def test_duplicate_means_two_documents_of_one_type() -> None:
    i = inv(
        [doc(1, DocType.GRADUATION_LETTER), doc(2, DocType.GRADUATION_LETTER, flags=("duplicate",))]
    )
    assert i.required["bachelor_certificate"] == DUP


def test_two_different_accepted_types_are_present_not_duplicate() -> None:
    i = inv([doc(1, DocType.BACHELOR_CERT), doc(2, DocType.GRADUATION_LETTER)])
    assert i.required["bachelor_certificate"] == P


def test_extras_and_unknowns() -> None:
    i = inv(
        [
            doc(1, DocType.CV),
            doc(2, DocType.UNKNOWN, conf=0.0),
            doc(3, DocType.UNREADABLE, conf=1.0),
            doc(4, DocType.PHD_CERT),  # not required for a Lecturer: an extra
        ]
    )
    assert i.extras == ("F1#p1-1", "F4#p1-1")
    assert i.unknowns == ("F2#p1-1", "F3#p1-1")


def test_accept_equivalency_switch() -> None:
    req = Requirement(name="master_certificate", any_of=(DocType.MASTER_CERT,),
                      accept_equivalency=True)  # fmt: skip
    i = build_inventory("A1", None, [doc(1, DocType.EQUIVALENCY)], (req,), MIN)
    assert i.required == {"master_certificate": P}


@pytest.mark.parametrize(
    "flag,code",
    [
        ("misfiled", "misfiled"),
        ("slot_conflict", "slot_conflict"),
        ("multi_document_file", "multi_document_file"),
    ],
)
def test_document_flags_become_issues(flag: str, code: str) -> None:
    i = inv([doc(1, DocType.NATIONAL_ID), doc(2, DocType.BACHELOR_CERT, flags=(flag,))])
    assert code in [x.code for x in i.issues]
    assert all(x.stage == 1 and x.applicant_id == "A1" for x in i.issues)
