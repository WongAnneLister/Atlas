"""Commit 39: a refund request is written only after the customer confirms it."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langgraph.types import Command

from support_agent.graph.build import build_graph, route_refund_confirmed
from support_agent.graph.nodes.refund import RefundPath
from support_agent.graph.nodes.rewrite import reset_turn
from support_agent.graph.state import ConversationState
from support_agent.orders.service import OrderService
from test_refund_flow import DecisionFake, deps, yes_decision

QUESTION = "Could I send back the items from ORD-000001 and get my money back?"
UNTIL_CARD = [
    "input_guard",
    "rewrite",
    "classify",
    "after_sales",
    "refund_identify",
    "refund_load",
    "refund_retrieve",
    "refund_decide",
]
CONFIG = {"configurable": {"thread_id": "confirm"}}


def request_count(service: OrderService) -> int:
    with service.repository.connection() as connection:
        return int(connection.exec_driver_sql("SELECT COUNT(*) FROM refund_requests").fetchone()[0])


def ask(graph: Any, question: str = QUESTION) -> dict[str, Any]:
    return graph.invoke(
        {"messages": [HumanMessage(content=question)], "customer_id": "CUST-0001"}, CONFIG
    )


def test_yes_decision_shows_a_card_before_any_write(seeded: Any) -> None:
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with deps(settings, service, main) as graph_deps:
        paused = ask(build_graph(graph_deps))
    [card] = paused["__interrupt__"]
    item = order.items[0]
    assert card.value == {
        "type": "refund_confirm",
        "order_id": "ORD-000001",
        "items": [{"item_id": item.item_id, "name": item.name, "quantity": item.quantity}],
    }
    assert paused["trace"] == UNTIL_CARD
    assert request_count(service) == 0


def test_declined_card_writes_nothing_and_replies_with_the_decision(seeded: Any) -> None:
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with deps(settings, service, main) as graph_deps:
        graph = build_graph(graph_deps)
        ask(graph)
        result = graph.invoke(Command(resume="decline"), CONFIG)
    assert result["trace"] == [*UNTIL_CARD, "refund_confirm", "eligibility_reply", "output_guard"]
    assert result["refund_confirmed"] is False
    assert result["refund_request"] is None
    assert result["handoff"] is None
    assert "I have not started a return" in result["answer"]
    assert request_count(service) == 0
    assert main.decision_calls == 1


@pytest.mark.parametrize("reply", ["confirm", "Yes "])
def test_confirmed_card_writes_one_request(seeded: Any, reply: str) -> None:
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with deps(settings, service, main) as graph_deps:
        graph = build_graph(graph_deps)
        ask(graph)
        result = graph.invoke(Command(resume=reply), CONFIG)
    assert result["trace"] == [*UNTIL_CARD, "refund_confirm", "refund_act", "output_guard"]
    assert result["refund_request"]["order_id"] == "ORD-000001"
    assert request_count(service) == 1


@pytest.mark.parametrize("eligible", ["no", "needs_human"])
def test_no_card_when_nothing_would_be_written(seeded: Any, eligible: str) -> None:
    settings, service = seeded
    decision = {"eligible": eligible, "items": [], "reasons": ["Outside [1]."], "citations": [1]}
    main = DecisionFake(responses=["unused"], decisions=[decision])
    with deps(settings, service, main) as graph_deps:
        result = ask(build_graph(graph_deps), "Refund ORD-000003")
    assert "__interrupt__" not in result
    assert "refund_confirm" not in result["trace"]
    assert request_count(service) == 0


def test_switch_off_keeps_the_direct_write(seeded: Any) -> None:
    settings, service = seeded
    settings.refund.confirm_before_request = False
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with deps(settings, service, main) as graph_deps:
        result = ask(build_graph(graph_deps), "Refund ORD-000001")
    assert result["trace"][-3:] == ["refund_decide", "refund_act", "output_guard"]
    assert request_count(service) == 1


def test_act_never_writes_an_unconfirmed_yes(seeded: Any) -> None:
    """The write guard holds even if a route reached the act step without a confirm."""
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with deps(settings, service, main) as graph_deps:
        graph = build_graph(graph_deps)
        paused = ask(graph)
        state = ConversationState.model_validate(graph.get_state(CONFIG).values)
        assert paused["__interrupt__"]
        result = RefundPath(graph_deps).act(state)
    assert result["handoff"].reason.value == "policy_requires_human"
    assert request_count(service) == 0


def test_route_and_turn_reset() -> None:
    assert route_refund_confirmed(ConversationState(refund_confirmed=False)) == "eligibility_reply"
    assert route_refund_confirmed(ConversationState(refund_confirmed=True)) == "refund_act"
    assert route_refund_confirmed(ConversationState()) == "refund_act"
    own = ConversationState(own_order=True)
    assert route_refund_confirmed(own) == "eligibility_reply"  # no card: decide-only (38)
    assert route_refund_confirmed(own.model_copy(update={"refund_confirmed": True})) == "refund_act"
    assert reset_turn()["refund_confirmed"] is None
