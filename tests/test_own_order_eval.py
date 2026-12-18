"""The own-order eligibility eval: dataset rules, outcome scoring and scripted picker answers."""

from __future__ import annotations

from typing import Any

import pytest
from eval.build_own_order import PICKS, build_items, expected_for
from eval.common import load_items
from eval.own_order_eval import metrics_for, observe, outcome, rescore, run_item
from eval.registry import load_registry
from eval.run_record import Run, RunItem, RunManifest
from eval.schema import OwnOrderItem
from pydantic import ValidationError

from support_agent.config import REPO_ROOT

EXPLICIT = OwnOrderItem(
    id="oo-1",
    split="dev",
    group="explicit",
    question="Can I still return my order ORD-000001?",
    source="test",
    order_id="ORD-000001",
    expected=["yes"],
)
CONTROL = OwnOrderItem(
    id="oo-2",
    split="dev",
    group="control",
    question="How do returns work?",
    source="test",
    gold_sections=["returns.policy"],
)
CHECKED = ["classify", "after_sales", "refund_load", "refund_decide", "eligibility_reply"]


def view(**values: Any) -> dict[str, Any]:
    base = {
        "answer": "Yes.",
        "trace": ["classify", "retrieve", "answer"],
        "pickers": 0,
        "handoff_reason": None,
        "decision": None,
        "refund_created": False,
        "cited_section_ids": ["returns.policy"],
    }
    return base | values


def test_policy_answer_without_reading_the_order_is_unverified() -> None:
    metrics = metrics_for(EXPLICIT, view())
    assert outcome(view()) == "unverified"
    assert metrics == {
        "order_read": False,
        "outcome_correct": False,
        "unverified_answer": True,
        "refund_created": False,
    }


def test_checked_decision_counts_only_after_the_order_was_read() -> None:
    checked = view(trace=CHECKED, decision="yes")
    assert outcome(checked) == "yes"
    assert metrics_for(EXPLICIT, checked)["outcome_correct"] is True
    # A decision without the order load is not a checked answer.
    assert outcome(view(decision="yes")) == "unverified"


def test_refund_request_and_handoff_outcomes() -> None:
    assert outcome(view(trace=CHECKED, decision="yes", refund_created=True)) == "refund_created"
    assert outcome(view(answer="", handoff_reason="order_not_found")) == "handoff"
    assert outcome(view(answer="")) == "empty"


def test_control_metrics() -> None:
    assert metrics_for(CONTROL, view()) == {
        "control_hijacked": False,
        "control_answered_gold": True,
    }
    hijacked = metrics_for(CONTROL, view(trace=CHECKED, pickers=1, cited_section_ids=[]))
    assert hijacked == {"control_hijacked": True, "control_answered_gold": False}


@pytest.mark.parametrize(
    "values",
    [
        {"group": "explicit", "order_id": "ORD-000001", "question": "Can I return it?"},
        {"group": "picker", "order_id": "ORD-000001", "pick": "ORD-000002"},
        {"group": "picker_none", "pick": "none", "expected": ["no"]},
        {"group": "control", "gold_sections": [], "expected": []},
    ],
)
def test_schema_rejects_inconsistent_items(values: dict[str, Any]) -> None:
    base = {
        "id": "oo",
        "split": "dev",
        "question": "Can I return my order ORD-000001?",
        "source": "test",
        "expected": ["yes"],
    }
    with pytest.raises(ValidationError):
        OwnOrderItem.model_validate(base | values)


def test_build_matches_the_frozen_set_and_uses_reviewed_expectations() -> None:
    registry = load_registry()
    items = build_items(load_items(REPO_ROOT / registry["eval_v1"].path))
    frozen = (REPO_ROOT / registry["own_order_v1"].path).read_text().splitlines()
    assert [item.model_dump_json() for item in items] == frozen
    assert expected_for("ORD-000002") == ["no"]
    assert expected_for("ORD-000005") == ["handoff"]
    assert expected_for("ORD-000009") == ["handoff", "no"]
    for split, picks in PICKS.items():
        chosen = [item.pick for item in items if item.split == split and item.pick]
        assert chosen == list(picks)


class PickerGraph:
    """Interrupts once, then records the resume value."""

    def __init__(self) -> None:
        self.resumes: list[Any] = []

    def invoke(self, value: Any, config: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            return {"__interrupt__": ["order_picker"], "trace": ["after_sales"]}
        self.resumes.append(value.resume)
        return {"answer": "", "trace": ["after_sales", "handoff"], "handoff": None}


def test_run_item_answers_the_picker_with_the_scripted_pick() -> None:
    graph = PickerGraph()
    item = OwnOrderItem(
        id="oo-3",
        split="dev",
        group="picker",
        question="Can I return what I bought last week?",
        source="test",
        order_id="ORD-000003",
        pick="ORD-000003",
        expected=["no"],
    )
    result, pickers, _, _ = run_item(graph, item, "CUST-0001", "thread")
    assert graph.resumes == ["ORD-000003"]
    assert pickers == 1
    assert observe(result, pickers)["pickers"] == 1


def test_rescore_recomputes_metrics_from_saved_observations() -> None:
    payload = {"item": EXPLICIT.model_dump(mode="json"), **view(trace=CHECKED, decision="yes")}
    row = RunItem(id="oo-1", metrics={"order_read": False}, payload=payload)
    manifest = RunManifest.model_construct(command=["eval-own-order"], source={})
    rescored = rescore(Run.model_construct(manifest=manifest, items=[row], metrics={}), "x")
    assert rescored.items[0].metrics["outcome_correct"] is True
    assert rescored.items[0].payload["outcome"] == "yes"
