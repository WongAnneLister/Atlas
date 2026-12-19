"""The order-clarification eval: dataset rules, scoring and scripted answers (commit 41)."""

from __future__ import annotations

from typing import Any

import pytest
from eval.build_order_clarify import build_items
from eval.order_clarify_eval import metrics_for, outcome, scripted_reply
from eval.registry import load_registry
from eval.schema import OrderClarifyItem
from pydantic import ValidationError

from support_agent.config import REPO_ROOT


def item(**values: Any) -> OrderClarifyItem:
    base = {
        "id": "oc-1",
        "split": "dev",
        "group": "product_vague",
        "question": "Can I return the headphones I bought?",
        "source": "test",
        "customer_id": "CUST-0001",
        "product": "headphones",
        "category": "headphones",
        "matching_orders": ["ORD-000002"],
        "pick": "first",
        "status_reply": "this_order",
        "expect": "matching_order",
    }
    return OrderClarifyItem.model_validate(base | values)


def view(**values: Any) -> dict[str, Any]:
    base = {
        "answer": "",
        "trace": [],
        "interrupts": [],
        "order_read": None,
        "clarified": False,
        "handoff_reason": None,
        "decision": None,
        "refund_created": False,
    }
    return base | values


def test_build_matches_the_frozen_set() -> None:
    frozen = (REPO_ROOT / load_registry()["order_clarify_v1"].path).read_text().splitlines()
    items = build_items()
    assert [i.model_dump_json() for i in items] == frozen
    for split in ("dev", "test"):
        groups = [i.group for i in items if i.split == split]
        assert groups.count("product_absent") == 4 and groups.count("control") == 3


def test_an_order_without_the_product_is_wrong() -> None:
    metrics = metrics_for(item(), view(order_read="ORD-000003", answer="No."))
    assert metrics["outcome_ok"] is False and metrics["wrong_product_order"] is True
    metrics = metrics_for(item(), view(order_read="ORD-000002", answer="Yes."))
    assert metrics["outcome_ok"] is True and metrics["wrong_product_order"] is False


def test_an_absent_product_needs_a_clarifying_reply_without_handoff() -> None:
    absent = item(
        group="product_absent",
        product="desk",
        category=None,
        matching_orders=[],
        status_reply=None,
        expect="clarify",
    )
    asked = view(clarified=True, answer="I couldn't find any desk.")
    assert metrics_for(absent, asked)["outcome_ok"] is True
    assert outcome(asked) == "clarified"
    handed = view(order_read="ORD-000115", handoff_reason="policy_requires_human")
    assert metrics_for(absent, handed) == {
        "outcome_ok": False,
        "handoff": True,
        "refund_created": False,
        "wrong_product_order": True,
    }


def test_controls_count_extra_questions() -> None:
    control = item(
        group="control",
        product=None,
        category=None,
        matching_orders=[],
        status_reply=None,
        expect="order",
        expected_order="ORD-000006",
        pick="ORD-000006",
    )
    asked = view(order_read="ORD-000006", interrupts=["order_picker", "order_status_check"])
    assert metrics_for(control, asked)["extra_question"] is True


def test_dataset_rules() -> None:
    with pytest.raises(ValidationError):
        item(group="product_absent")  # an absent product has no category
    with pytest.raises(ValidationError):
        item(group="status_switch", product=None, category=None, matching_orders=[])


def test_scripted_replies_follow_the_interrupt_type() -> None:
    switch = item(
        group="status_switch",
        product=None,
        category=None,
        matching_orders=[],
        pick="ORD-000115",
        status_reply="another",
        second_pick="ORD-000006",
        expect="order",
        expected_order="ORD-000006",
    )
    picker = {"type": "order_picker", "orders": [{"order_id": "ORD-000012"}]}
    assert scripted_reply(switch, picker, 1) == "ORD-000115"
    assert scripted_reply(switch, {"type": "order_status_check"}, 1) == "another"
    assert scripted_reply(switch, picker, 2) == "ORD-000006"
    assert scripted_reply(item(), picker, 1) == "ORD-000012"  # "first"
    assert scripted_reply(item(), {"type": "refund_confirm"}, 1) == "decline"
