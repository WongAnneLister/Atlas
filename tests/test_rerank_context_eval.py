"""Offline rendering of the rerank-context comparison (no Milvus, no model)."""

from __future__ import annotations

from eval.rerank_context import _count, render, retrieval_rows
from eval.schema import EvalItem
from eval.sweep import GateScore


def _score(i: str, answerable: bool, score: float, ranked: list[str]) -> GateScore:
    return GateScore(
        id=i,
        group="basic_policy" if answerable else "no_answer",
        split="dev",
        answerable=answerable,
        score=score,
        signals={},
        ranked_section_ids=ranked,
    )


def _item(i: str, answerable: bool, gold: list[str]) -> EvalItem:
    return EvalItem(
        id=i,
        group="basic_policy" if answerable else "no_answer",
        split="dev",
        question="q?",
        gold_sections=gold,
        answer_points=["a"] if answerable else [],
        answerable=answerable,
        source="test",
        reviewed=True,
    )


def test_counts_name_the_wrong_side_for_each_label() -> None:
    rows = [_score("a", True, 0.9, []), _score("b", True, 0.1, []), _score("n", False, 0.2, [])]
    assert _count(rows, 0.15, answerable=True) == "1/2"  # one answerable item rejected
    assert _count(rows, 0.15, answerable=False) == "1/1"  # the no-answer item passed
    vetoed = rows[2].model_copy(update={"vetoed": True})
    assert _count([vetoed], 0.15, answerable=False) == "0/1"


def test_report_shows_each_arm_at_its_threshold_and_dev_retrieval() -> None:
    items = {"a": _item("a", True, ["s1"]), "n": _item("n", False, [])}
    text_rows = [_score("a", True, 0.3, ["s2", "s1"]), _score("n", False, 0.01, ["s2"])]
    head_rows = [_score("a", True, 0.8, ["s1"]), _score("n", False, 0.02, ["s2"])]
    sets = ("dev", "test", "holdout_v1", "holdout_v2", "store_controls")
    results = {
        "text": {name: text_rows for name in sets},
        "heading": {name: head_rows for name in sets},
    }
    assert retrieval_rows(head_rows, items)["all"] == [1.0, 1.0]
    assert retrieval_rows(text_rows, items)["all"] == [1.0, 0.5]
    report = render(results, {"text": 0.15, "heading": 0.4}, 0.15, items, {"Git SHA": "x"})
    assert "| text (configured) | 0.15 |" in report
    assert "| heading | 0.40 | 0/1 | 0/1 |" in report
    assert "| all | 1.0000 | 0.5000 | 1.0000 | 1.0000 |" in report


def test_a_single_heading_arm_renders_without_the_configured_text_row() -> None:
    # 2026-11-29: `--arms heading` crashed on the configured-threshold row of the text arm.
    items = {"a": _item("a", True, ["s1"])}
    rows = [_score("a", True, 0.8, ["s1"])]
    sets = ("dev", "test", "holdout_v1", "holdout_v2", "store_controls")
    report = render({"heading": {n: rows for n in sets}}, {"heading": 0.3}, 0.15, items, {})
    assert "configured" not in report and "| heading | 0.30 |" in report
