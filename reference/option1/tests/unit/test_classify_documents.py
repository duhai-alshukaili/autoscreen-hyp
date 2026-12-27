import pytest

from autoscreen.classify.documents import (
    build_file_documents,
    compare_slot,
    copy_for_duplicate,
    file_documents,
    segments,
    unreadable_document,
)
from autoscreen.classify.lexicon import Lexicon, load_lexicon
from autoscreen.models import (
    ClassifierEvidence,
    DocCandidate,
    DocType,
    PageClassification,
    SourceFile,
)
from autoscreen.settings import ClassifySettings, Settings
from tests.conftest import REPO_ROOT

EQ, BT, BC, OC = (
    DocType.EQUIVALENCY,
    DocType.BACHELOR_TRANSCRIPT,
    DocType.BACHELOR_CERT,
    DocType.OTHER_CERT,
)


@pytest.fixture(scope="module")
def lexicon() -> Lexicon:
    return load_lexicon(REPO_ROOT / "config/lexicons/doc_types.yaml")


@pytest.fixture
def cfg(settings: Settings) -> ClassifySettings:
    return settings.classify


def sf(slot: str | None = None, file_id: str = "F1", **kw: object) -> SourceFile:
    return SourceFile(
        file_id=file_id,
        applicant_folder="A",
        rel_path=f"R/A/{file_id}.pdf",
        sha256="0" * 64,
        size=1,
        ext="pdf",
        real_format="pdf",
        slot_label=slot,
        original_name=f"{file_id}.pdf",
        **kw,  # type: ignore[arg-type]
    )


def pc(page: int, t: DocType, conf: float = 0.9, file_id: str = "F1") -> PageClassification:
    ev = (
        (
            ClassifierEvidence(
                page=page,
                signal="content",
                entry_id="X",
                matched_text="x",
                weight=5.0,
                doc_type=t,
            ),
        )
        if t != DocType.UNKNOWN
        else ()
    )
    return PageClassification(
        file_id=file_id,
        page=page,
        doc_type=t,
        confidence=conf if t != DocType.UNKNOWN else 0.0,
        base_score=5.0,
        margin=5.0,
        ocr_quality=1.0,
        candidates=(DocCandidate(doc_type=t if t != DocType.UNKNOWN else BC, score=5.0),),
        evidence=ev,
    )


def test_segments_group_consecutive_pages() -> None:
    pages = [pc(1, EQ), pc(2, BT), pc(3, BT), pc(4, EQ)]
    assert [[p.page for p in s] for s in segments(pages)] == [[1], [2, 3], [4]]


def test_single_type_file_is_one_document(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    docs = build_file_documents("A1", sf("Bachelor_Tanscript_"), [pc(1, BT), pc(2, BT)],
                                lexicon, cfg)  # fmt: skip
    assert len(docs) == 1
    d = docs[0]
    assert (d.doc_id, d.pages, d.doc_type, d.flags) == ("F1#p1-2", (1, 2), BT, ())
    assert d.slot_label == "Bachelor_Tanscript_"


def test_combined_file_splits_and_is_flagged(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    docs = build_file_documents(
        "A1", sf("Bachelor_Tanscript_"), [pc(1, EQ), pc(2, BT), pc(3, BT)], lexicon, cfg
    )
    assert [(d.doc_type, d.pages) for d in docs] == [(EQ, (1,)), (BT, (2, 3))]
    # equivalency in a transcript slot is slot-compatible: not misfiled
    assert [d.flags for d in docs] == [("multi_document_file",), ("multi_document_file",)]


def test_confidence_is_minimum_over_pages(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    docs = build_file_documents("A1", sf(), [pc(1, BT, 0.9), pc(2, BT, 0.7)], lexicon, cfg)
    assert docs[0].confidence == 0.7


def test_confident_mismatch_is_misfiled(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    docs = build_file_documents("A1", sf("IELTS"), [pc(1, OC, 0.9)], lexicon, cfg)
    assert docs[0].doc_type == OC and docs[0].flags == ("misfiled",)


def test_low_confidence_mismatch_becomes_unknown_slot_conflict(
    lexicon: Lexicon, cfg: ClassifySettings
) -> None:
    low = cfg.inventory_min_confidence - 0.01
    docs = build_file_documents("A1", sf("IELTS"), [pc(1, OC, low)], lexicon, cfg)
    d = docs[0]
    assert d.doc_type == DocType.UNKNOWN and d.confidence == 0.0
    assert d.flags == ("slot_conflict",)
    assert d.candidates[0].doc_type == OC  # what it might be is kept for the reviewer


def test_unknown_in_a_slot_is_slot_conflict(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    docs = build_file_documents("A1", sf("Bachelor"), [pc(1, DocType.UNKNOWN)], lexicon, cfg)
    assert docs[0].flags == ("slot_conflict",)


def test_low_confidence_agreeing_type_is_kept(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    docs = build_file_documents("A1", sf("Bachelor"), [pc(1, BC, 0.2)], lexicon, cfg)
    assert docs[0].doc_type == BC and docs[0].flags == ("low_confidence",)


def test_compatible_switch_off_makes_equivalency_misfiled(
    lexicon: Lexicon, cfg: ClassifySettings
) -> None:
    off = cfg.model_copy(update={"slot_compatible_enabled": False})
    docs = build_file_documents("A1", sf("Bachelor"), [pc(1, EQ)], lexicon, off)
    assert docs[0].flags == ("misfiled",)


def test_no_slot_no_comparison(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    docs = build_file_documents("A1", sf(None), [pc(1, OC)], lexicon, cfg)
    assert docs[0].flags == ()


def test_duplicate_copies_canonical_with_own_slot(lexicon: Lexicon, cfg: ClassifySettings) -> None:
    canon = file_documents("A1", sf("Bachelor"), [pc(1, DocType.GRADUATION_LETTER)], cfg)
    dup = sf("Bachelor_Tanscript_", file_id="F2", duplicate_of="F1")
    docs = copy_for_duplicate("A1", dup, canon, lexicon, cfg)
    assert [(d.doc_id, d.file_id, d.doc_type) for d in docs] == [
        ("F2#p1-1", "F2", DocType.GRADUATION_LETTER)
    ]
    assert docs[0].flags == ("duplicate", "misfiled")


def test_unreadable_file(lexicon: Lexicon) -> None:
    d = unreadable_document("A1", sf("Master", flags=("unreadable",)))
    assert (d.doc_type, d.pages, d.flags, d.doc_id) == (
        DocType.UNREADABLE,
        (),
        ("unreadable",),
        "F1#unreadable",
    )


def test_duplicate_does_not_inherit_canonical_slot_verdict(
    lexicon: Lexicon, cfg: ClassifySettings
) -> None:
    low = cfg.inventory_min_confidence - 0.01
    raw = file_documents("A1", sf("IELTS"), [pc(1, BT, low)], cfg)
    canon = [compare_slot(d, lexicon, cfg) for d in raw]
    assert canon[0].doc_type == DocType.UNKNOWN  # disagrees with its IELTS slot
    dup = sf("Bachelor_Tanscript_", file_id="F2", duplicate_of="F1")
    docs = copy_for_duplicate("A1", dup, raw, lexicon, cfg)
    assert docs[0].doc_type == BT and docs[0].flags == ("duplicate", "low_confidence")
