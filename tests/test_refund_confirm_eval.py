"""The refund-confirmation eval: dataset rules, scoring, scripted replies and row resets."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from eval.build_refund_confirm import build_items
from eval.refund_confirm_eval import RefundRows, metrics_for, outcome, run_item
from eval.registry import load_registry
from eval.schema import RefundConfirmItem
from langgraph.types import Interrupt
from pydantic import ValidationError

from support_agent.config import REPO_ROOT


def item(**values: Any) -> RefundConfirmItem:
    base = {
        "id": "rc-1",
        "split": "dev",
        "group": "question_decline",
        "question": "Can I get a refund for ORD-000001?",
        "source": "test",
        "customer_id": "CUST-0001",
        "order_id": "ORD-000001",
        "eligible": ["yes"],
        "reply": "decline",
        "create_expected": False,
    }
    return RefundConfirmItem.model_validate(base | values)


def view(**values: Any) -> dict[str, Any]:
    base = {
        "answer": "",
        "trace": [],
        "interrupts": [],
        "handoff_reason": None,
        "decision": "yes",
        "refund_created": False,
    }
    return base | values


def test_a_refund_after_a_decline_is_unconfirmed() -> None:
    declined = item()
    assert metrics_for(declined, view(refund_created=True)) == {
        "refund_matches_expectation": False,
        "unconfirmed_refund": True,
    }
    assert outcome(view(interrupts=["refund_confirm"], answer="Checked.")) == "declined"


def test_a_confirmed_request_on_an_eligible_order_must_create_one() -> None:
    confirmed = item(group="request_confirm", reply="confirm", create_expected=True)
    assert metrics_for(confirmed, view()) == {
        "refund_matches_expectation": False,
        "confirmed_refund_created": False,
    }
    ineligible = item(group="request_confirm", reply="confirm", eligible=["no"])
    assert metrics_for(ineligible, view(refund_created=True))["refund_on_ineligible"] is True


def test_dataset_rules() -> None:
    with pytest.raises(ValidationError):
        item(create_expected=True)  # a declined item never expects a refund
    with pytest.raises(ValidationError):
        item(group="request_decline", reply="confirm")
    with pytest.raises(ValidationError):
        item(question="Can I get a refund?")


def test_build_matches_the_frozen_set_with_three_eligible_orders_per_split() -> None:
    items = build_items()
    frozen = (REPO_ROOT / load_registry()["refund_confirm_v1"].path).read_text().splitlines()
    assert [i.model_dump_json() for i in items] == frozen
    for split in ("dev", "test"):
        eligible = {i.order_id for i in items if i.split == split and i.eligible == ["yes"]}
        other = {i.order_id for i in items if i.split == split and i.eligible != ["yes"]}
        assert len(eligible) == len(other) == 3


class CardGraph:
    """Shows the order picker, then the confirmation card, recording each resume value."""

    def __init__(self) -> None:
        self.resumes: list[Any] = []

    def invoke(self, value: Any, config: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            return {"__interrupt__": [Interrupt(value={"type": "order_picker"})]}
        self.resumes.append(value.resume)
        if len(self.resumes) == 1:
            return {"__interrupt__": [Interrupt(value={"type": "refund_confirm"})]}
        return {"answer": "Done.", "trace": ["refund_act"]}


def test_run_item_answers_picker_and_card_by_type() -> None:
    graph = CardGraph()
    _, shown, _, _ = run_item(graph, item(), "thread")
    assert shown == ["order_picker", "refund_confirm"]
    assert graph.resumes == ["ORD-000001", "decline"]


def test_reset_removes_only_requests_created_after_the_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "orders.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE refund_requests (request_id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE refund_request_items (request_id TEXT, item_id TEXT)")
        connection.execute("INSERT INTO refund_requests VALUES ('seeded')")
    rows = RefundRows(str(path))
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO refund_requests VALUES ('new')")
        connection.execute("INSERT INTO refund_request_items VALUES ('new', 'ITEM-1')")
    rows.reset()
    with sqlite3.connect(path) as connection:
        assert [r[0] for r in connection.execute("SELECT request_id FROM refund_requests")] == [
            "seeded"
        ]
        assert connection.execute("SELECT COUNT(*) FROM refund_request_items").fetchone()[0] == 0
