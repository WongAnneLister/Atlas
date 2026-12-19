"""Commit 41: ask the customer back when the named product or the picked order looks wrong."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langgraph.types import Command

from support_agent.graph.build import build_graph
from support_agent.graph.clarify_text import clarify_replies
from support_agent.graph.intents import Intent
from support_agent.graph.nodes.order_clarify import catalog_text
from support_agent.graph.nodes.rewrite import reset_turn
from support_agent.orders.models import Order
from support_agent.orders.service import OrderService
from test_graph import StructuredFake
from test_own_order_eligibility import make_deps, request_count
from test_refund_flow import DecisionFake, yes_decision

CUSTOMER = "CUST-0001"
DELIVERED = {"delivered", "partially_refunded"}


def fast(*products: dict[str, Any] | Exception) -> StructuredFake:
    return StructuredFake(
        responses=["unused"],
        predictions=[{"intent": Intent.REFUND_REQUEST, "confidence": 0.99}],
        products=list(products),
    )


def orders(service: OrderService) -> list[Order]:
    return service.list_recent_orders(CUSTOMER, 100)


def categories(order: Order) -> set[str]:
    return {item.category for item in order.items}


def split_category(service: OrderService) -> tuple[str, list[Order], list[Order]]:
    """A category some of the customer's orders hold and some do not."""
    all_orders = orders(service)
    for category in sorted(service.product_categories()):
        holding = [o for o in all_orders if category in categories(o)]
        if holding and len(holding) < len(all_orders):
            return category, holding, [o for o in all_orders if o not in holding]
    raise AssertionError("fixture has no category that splits the orders")


def start(graph: Any, question: str, thread: str) -> tuple[dict[str, Any], dict[str, Any]]:
    config = {"configurable": {"thread_id": thread}}
    result = graph.invoke(
        {"messages": [HumanMessage(content=question)], "customer_id": CUSTOMER}, config
    )
    return result, config


def card(result: dict[str, Any]) -> dict[str, Any]:
    return result["__interrupt__"][0].value


@pytest.fixture
def checks(seeded: Any) -> Any:
    settings, service = seeded
    settings.refund.product_check = True
    settings.refund.status_check = True
    settings.refund.status_check_statuses = [
        "pending",
        "paid",
        "shipped",
        "in_transit",
        "cancelled",
        "refunded",
    ]
    return settings, service


def test_a_product_in_no_order_gets_a_question_not_a_picker(checks: Any) -> None:
    settings, service = checks
    main = DecisionFake(responses=["unused"], decisions=[])
    with make_deps(settings, service, main, fast({"product": "desk"})) as deps:
        result, _ = start(build_graph(deps), "I bought a desk, can I return it?", "absent")
    assert "__interrupt__" not in result
    assert result["trace"][-4:] == ["classify", "after_sales", "order_clarify", "output_guard"]
    assert result["handoff"] is None
    assert "refund_load" not in result["trace"] and main.decision_calls == 0
    expected = clarify_replies()["not_found"].format(
        product="desk", categories=catalog_text(service.product_categories())
    )
    assert result["answer"] == expected


def test_a_sold_product_lists_only_orders_that_hold_it(checks: Any) -> None:
    settings, service = checks
    category, holding, _ = split_category(service)
    product = {"product": "gadget", "category": category}
    main = DecisionFake(responses=["unused"], decisions=[])
    with make_deps(settings, service, main, fast(product)) as deps:
        result, _ = start(build_graph(deps), "Can I return the gadget I bought?", "vague")
    picker = card(result)
    assert picker["type"] == "order_picker"
    assert picker["prompt"] == "Which order has the gadget?"
    shown = [choice["order_id"] for choice in picker["orders"]]
    limit = settings.orders.recent_limit
    assert shown == [o.order_id for o in holding][:limit]


def test_a_named_order_without_the_product_asks_which_order_has_it(checks: Any) -> None:
    settings, service = checks
    category, holding, lacking = split_category(service)
    wrong = lacking[0].order_id
    main = DecisionFake(responses=["unused"], decisions=[])
    product = {"product": "gadget", "category": category}
    with make_deps(settings, service, main, fast(product)) as deps:
        result, _ = start(build_graph(deps), f"Can I return the gadget from {wrong}?", "wrong")
    picker = card(result)
    assert picker["prompt"] == f"Order {wrong} doesn't include any gadget. Which order has it?"
    assert wrong not in [choice["order_id"] for choice in picker["orders"]]
    assert {choice["order_id"] for choice in picker["orders"]} <= {o.order_id for o in holding}


def test_a_named_order_with_the_product_goes_straight_to_the_order(checks: Any) -> None:
    settings, service = checks
    category, holding, _ = split_category(service)
    right = holding[0]
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(right)])
    product = {"product": "gadget", "category": category}
    with make_deps(settings, service, main, fast(product)) as deps:
        result, _ = start(build_graph(deps), f"Can I return the gadget from {right.order_id}?", "r")
    assert result["trace"][3:6] == ["after_sales", "refund_identify", "refund_load"]
    assert result["refund_order_id"] == right.order_id


@pytest.mark.parametrize("failure", ["off", "error", "no_product"])
def test_without_a_product_check_the_picker_is_unchanged(checks: Any, failure: str) -> None:
    settings, service = checks
    settings.refund.product_check = failure != "off"
    answer: dict[str, Any] | Exception = (
        TimeoutError("fast model down") if failure == "error" else {}
    )
    main = DecisionFake(responses=["unused"], decisions=[])
    with make_deps(settings, service, main, fast(answer)) as deps:
        result, _ = start(build_graph(deps), "Can I return the desk I bought?", failure)
    picker = card(result)
    assert "prompt" not in picker
    recent = service.list_recent_orders(CUSTOMER)
    assert [c["order_id"] for c in picker["orders"]] == [o.order_id for o in recent]


def undelivered_and_delivered(service: OrderService) -> tuple[Order, Order]:
    all_orders = orders(service)
    waiting = next(o for o in all_orders if o.status.value not in DELIVERED)
    done = next(o for o in all_orders if o.status.value in DELIVERED)
    return waiting, done


def test_a_picked_undelivered_order_asks_and_can_switch(checks: Any) -> None:
    settings, service = checks
    waiting, done = undelivered_and_delivered(service)
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(done)])
    with make_deps(settings, service, main, fast()) as deps:
        graph = build_graph(deps)
        result, config = start(graph, "Can I return what I bought?", "switch")
        result = graph.invoke(Command(resume=waiting.order_id), config)
        status = card(result)
        assert status["type"] == "order_status_check"
        assert status["order_id"] == waiting.order_id
        assert status["prompt"].endswith("Did you mean a different order?")
        result = graph.invoke(Command(resume="another"), config)
        again = card(result)
        assert again["type"] == "order_picker"
        assert again["prompt"] == "Which order did you mean?"
        assert waiting.order_id not in [c["order_id"] for c in again["orders"]]
        result = graph.invoke(Command(resume=done.order_id), config)
    assert result["refund_order_id"] == done.order_id
    trace = result["trace"]
    assert trace[trace.index("refund_identify") :][:5] == [
        "refund_identify",
        "refund_load",
        "refund_status_check",
        "refund_load",
        "refund_retrieve",
    ]
    assert main.decision_calls == 1  # only the switched-to order is decided


def test_keeping_the_undelivered_order_continues_as_before(checks: Any) -> None:
    settings, service = checks
    waiting, _ = undelivered_and_delivered(service)
    unsure = {"eligible": "needs_human", "items": [], "reasons": [], "citations": []}
    main = DecisionFake(responses=["unused"], decisions=[unsure])
    with make_deps(settings, service, main, fast()) as deps:
        graph = build_graph(deps)
        result, config = start(graph, "Can I return what I bought?", "keep")
        graph.invoke(Command(resume=waiting.order_id), config)
        result = graph.invoke(Command(resume="this_order"), config)
    assert result["refund_order_id"] == waiting.order_id
    assert result["refund_status_confirmed"] == waiting.order_id
    assert "refund_status_check" in result["trace"]
    assert result["handoff"].reason.value == "policy_requires_human"
    assert request_count(service) == 0


def test_another_then_none_hands_off_order_not_found(checks: Any) -> None:
    settings, service = checks
    waiting, _ = undelivered_and_delivered(service)
    main = DecisionFake(responses=["unused"], decisions=[])
    with make_deps(settings, service, main, fast()) as deps:
        graph = build_graph(deps)
        _, config = start(graph, "Can I return what I bought?", "none")
        graph.invoke(Command(resume=waiting.order_id), config)
        graph.invoke(Command(resume="another"), config)
        result = graph.invoke(Command(resume="none"), config)
    assert result["handoff"].reason.value == "order_not_found"
    assert main.decision_calls == 0


@pytest.mark.parametrize("case", ["switched_off", "named_order"])
def test_no_status_card_when_off_or_when_the_order_was_named(checks: Any, case: str) -> None:
    settings, service = checks
    settings.refund.status_check = case != "switched_off"
    waiting, _ = undelivered_and_delivered(service)
    unsure = {"eligible": "needs_human", "items": [], "reasons": [], "citations": []}
    main = DecisionFake(responses=["unused"], decisions=[unsure])
    with make_deps(settings, service, main, fast()) as deps:
        graph = build_graph(deps)
        if case == "named_order":
            result, _ = start(graph, f"Can I return {waiting.order_id}?", case)
        else:
            _, config = start(graph, "Can I return what I bought?", case)
            result = graph.invoke(Command(resume=waiting.order_id), config)
    assert "__interrupt__" not in result
    assert "refund_status_check" not in result["trace"]
    assert result["handoff"].reason.value == "policy_requires_human"


def test_reset_clears_the_clarification_state() -> None:
    reset = reset_turn()
    assert reset["refund_product"] is None
    assert reset["refund_status_confirmed"] is None
