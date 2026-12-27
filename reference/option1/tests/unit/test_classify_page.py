import pytest

from autoscreen.classify.page import decide, ocr_quality, score
from autoscreen.models import ClassifierEvidence, DocType, PageText, TextSource
from autoscreen.settings import ClassifySettings, Settings

BC, BT, MC = DocType.BACHELOR_CERT, DocType.BACHELOR_TRANSCRIPT, DocType.MASTER_CERT


def ev(
    doc_type: DocType, weight: float, signal: str = "content", negative: bool = False
) -> ClassifierEvidence:
    return ClassifierEvidence(
        page=1,
        signal=signal,
        entry_id=f"T-{doc_type.value}-{signal}-{weight}-{negative}",
        matched_text="x",
        weight=weight,
        doc_type=doc_type,
        negative=negative,
    )


@pytest.fixture
def cfg(settings: Settings) -> ClassifySettings:
    # Round numbers for boundary tests: min score 2.0, min margin 1.0, all multipliers 1
    # except metadata 0.1.
    return settings.classify.model_copy(
        update={
            "classify_min_score": 2.0,
            "classify_min_margin": 1.0,
            "weights": settings.classify.weights.model_copy(
                update={"content": 1.0, "structural": 1.0, "layout": 1.0, "metadata": 0.1}
            ),
        }
    )


def test_score_applies_multipliers_and_negatives(cfg: ClassifySettings) -> None:
    s = score([ev(BC, 3), ev(BC, 1, negative=True), ev(BC, 2, signal="metadata")], cfg.weights)
    assert s[BC] == (2.0, 2.2)


def test_exactly_at_threshold_and_margin_is_typed(cfg: ClassifySettings) -> None:
    d = decide([ev(BC, 2.0), ev(BT, 1.0)], cfg, quality=1.0)
    assert d.doc_type == BC
    assert d.base_score == 2.0 and d.margin == 1.0


def test_just_below_threshold_is_unknown(cfg: ClassifySettings) -> None:
    d = decide([ev(BC, 1.99)], cfg, quality=1.0)
    assert d.doc_type == DocType.UNKNOWN
    assert [c.doc_type for c in d.candidates] == [BC]


def test_just_below_margin_is_unknown_with_top_two(cfg: ClassifySettings) -> None:
    d = decide([ev(BC, 3.0), ev(BT, 2.01), ev(MC, 0.5)], cfg, quality=1.0)
    assert d.doc_type == DocType.UNKNOWN
    assert [c.doc_type for c in d.candidates[:2]] == [BC, BT]
    assert d.confidence == 0.0


def test_metadata_never_pushes_over_threshold(cfg: ClassifySettings) -> None:
    # base 1.95 + metadata 0.1 = total 2.05: still UNKNOWN, the threshold uses base only.
    d = decide([ev(BC, 1.95), ev(BC, 1.0, signal="metadata")], cfg, quality=1.0)
    assert d.doc_type == DocType.UNKNOWN


def test_metadata_breaks_a_tie_in_ranking(cfg: ClassifySettings) -> None:
    d = decide([ev(BT, 3.0), ev(BC, 3.0), ev(BC, 1.0, signal="metadata")], cfg, quality=1.0)
    assert [c.doc_type for c in d.candidates[:2]] == [BC, BT]
    assert d.doc_type == DocType.UNKNOWN  # margin 0.1 < 1.0


def test_exact_tie_ordered_by_taxonomy(cfg: ClassifySettings) -> None:
    d = decide([ev(BT, 3.0), ev(BC, 3.0)], cfg, quality=1.0)
    assert [c.doc_type for c in d.candidates] == [BC, BT]  # BACHELOR_CERT is declared first


def test_runner_up_is_zero_when_only_one_type_scores(cfg: ClassifySettings) -> None:
    d = decide([ev(BC, 2.5)], cfg, quality=1.0)
    assert d.doc_type == BC and d.margin == 2.5


def test_negative_only_types_do_not_count_as_runner_up(cfg: ClassifySettings) -> None:
    d = decide([ev(BC, 2.5), ev(BT, 4.0, negative=True)], cfg, quality=1.0)
    assert d.doc_type == BC and d.margin == 2.5


def test_no_evidence_is_unknown(cfg: ClassifySettings) -> None:
    d = decide([], cfg, quality=1.0)
    assert d.doc_type == DocType.UNKNOWN and d.candidates == ()


def test_confidence_formula(cfg: ClassifySettings) -> None:
    c = cfg.confidence  # S = base/score_sat, M = margin/margin_sat, Q = quality
    d = decide([ev(BC, c.score_saturation / 2)], cfg, quality=0.8)
    expected = 0.5 * min(1.0, (c.score_saturation / 2) / c.margin_saturation) * 0.8
    assert d.confidence == pytest.approx(expected, abs=1e-4)
    d = decide([ev(BC, c.score_saturation * 2)], cfg, quality=1.0)
    assert d.confidence == 1.0


def _page(source: TextSource, conf: float | None) -> PageText:
    return PageText(file_id="F1", page=1, source=source, raw_text="", norm_text="", mean_conf=conf)


def test_ocr_quality(cfg: ClassifySettings) -> None:
    full = cfg.confidence.ocr_conf_full
    assert ocr_quality(_page(TextSource.TEXT_LAYER, None), cfg) == 1.0
    assert ocr_quality(_page(TextSource.OCR, full), cfg) == 1.0
    assert ocr_quality(_page(TextSource.OCR, full / 2), cfg) == pytest.approx(0.5)
    assert ocr_quality(_page(TextSource.OCR, None), cfg) == 1.0  # no words: nothing to discount
