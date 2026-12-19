"""Commit 38: a policy question about the customer's own order is checked against that order.

Commit 40: when the checked answer is yes, the customer gets the confirmation card and can start
the refund request in the same turn; a decline keeps the decide-only reply.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langgraph.types import Command

from support_agent.config import Settings
from support_agent.graph.build import build_graph, route_by_path
from support_agent.graph.deps import GraphDeps
from support_agent.graph.intents import Intent, Path
from support_agent.graph.nodes.classify import ClassificationOutcome, Classifier
from support_agent.graph.nodes.eligibility import templates
from support_agent.graph.nodes.rewrite import reset_turn
from support_agent.graph.state import ConversationState
from support_agent.orders.service import OrderService
from test_graph import StructuredFake
from test_refund_flow import DecisionFake, FixedRetriever, answer_card, yes_decision

ELIGIBILITY_TRACE = [
    "input_guard",
    "rewrite",
    "classify",
    "after_sales",
    "refund_identify",
    "refund_load",
    "refund_retrieve",
    "refund_decide",
    "eligibility_reply",
    "output_guard",
]
# An eligible own order: the card is shown, then the reply follows the customer's choice.
CARD_TRACE = [*ELIGIBILITY_TRACE[:-2], "refund_confirm"]
CONFIG = {"configurable": {"thread_id": "own-order"}}


def classifier(intent: Intent = Intent.POLICY_QUESTION, *, own_order: bool = True) -> Any:
    return StructuredFake(
        responses=["unused"],
        predictions=[{"intent": intent, "confidence": 0.99}],
        own_orders=[own_order],
    )


def make_deps(
    settings: Settings, service: OrderService, main: DecisionFake, fast: StructuredFake
) -> GraphDeps:
    settings.gate.threshold = 0.5
    return GraphDeps(
        settings,
        fast_model=fast,
        main_model=main,
        retriever=FixedRetriever(),
        order_service=service,
    )


def ask(graph: Any, question: str, thread: str = "own-order") -> dict[str, Any]:
    return graph.invoke(
        {"messages": [HumanMessage(content=question)], "customer_id": "CUST-0001"},
        {"configurable": {"thread_id": thread}},
    )


def request_count(service: OrderService) -> int:
    with service.repository.connection() as connection:
        return int(connection.exec_driver_sql("SELECT COUNT(*) FROM refund_requests").fetchone()[0])


def test_eligible_order_shows_the_card_and_a_decline_gets_the_checked_yes(seeded: Any) -> None:
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with make_deps(settings, service, main, classifier()) as deps:
        graph = build_graph(deps)
        paused = ask(graph, "Can I still return my order ORD-000001?")
        card = paused["__interrupt__"][0].value
        assert card["type"] == "refund_confirm" and card["order_id"] == "ORD-000001"
        assert request_count(service) == 0  # nothing is written before the answer
        result = answer_card(graph, paused, CONFIG, "decline")
    assert result["trace"] == [*CARD_TRACE, "eligibility_reply", "output_guard"]
    assert result["intent"] == Intent.POLICY_QUESTION
    assert result["own_order"] is True
    assert result["refund_request"] is None
    assert request_count(service) == 0
    assert result["handoff"] is None
    item = order.items[0]
    assert f"{item.quantity} x {item.name}" in result["answer"]
    assert "I have not started a return" in result["answer"]
    assert [record["n"] for record in result["citations"]] == [1]


def test_eligible_order_confirmed_on_the_card_starts_the_request(seeded: Any) -> None:
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with make_deps(settings, service, main, classifier()) as deps:
        graph = build_graph(deps)
        result = answer_card(graph, ask(graph, "Can I still return my order ORD-000001?"), CONFIG)
    assert result["trace"] == [*CARD_TRACE, "refund_act", "output_guard"]
    assert result["own_order"] is True
    assert result["refund_request"]["order_id"] == "ORD-000001"
    assert request_count(service) == 1
    assert main.decision_calls == 1  # the resume does not decide again


def test_without_confirmation_an_eligible_order_keeps_the_decide_only_reply(seeded: Any) -> None:
    settings, service = seeded
    settings.refund.confirm_before_request = False
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with make_deps(settings, service, main, classifier()) as deps:
        result = ask(build_graph(deps), "Can I still return my order ORD-000001?")
    assert "__interrupt__" not in result
    assert result["trace"] == ELIGIBILITY_TRACE
    assert request_count(service) == 0


def test_ineligible_order_gets_a_cited_no(seeded: Any) -> None:
    settings, service = seeded
    no = {
        "eligible": "no",
        "items": [],
        "reasons": ["The 30-day return window from purchase has passed [1]."],
        "citations": [1],
    }
    main = DecisionFake(responses=["unused"], decisions=[no])
    settings.refund.decision_version = "v1"
    with make_deps(settings, service, main, classifier()) as deps:
        deps.retriever.text = "You can return products within 30 days of purchase."
        result = ask(build_graph(deps), "Is order ORD-000004 still eligible for a refund?")
    assert result["trace"] == ELIGIBILITY_TRACE
    assert result["handoff"] is None
    assert result["answer"].startswith(
        templates()["not_eligible"].format(order_id="ORD-000004").split(".")[0]
    )
    assert "return window" in result["answer"]
    assert result["refund_request"] is None


def test_uncertain_decision_hands_off(seeded: Any) -> None:
    settings, service = seeded
    unsure = {"eligible": "needs_human", "items": [], "reasons": [], "citations": []}
    main = DecisionFake(responses=["unused"], decisions=[unsure])
    with make_deps(settings, service, main, classifier()) as deps:
        result = ask(build_graph(deps), "Can I return my order ORD-000008?")
    assert result["trace"] == [*ELIGIBILITY_TRACE[:-1], "handoff", "output_guard"]
    assert result["handoff"].reason.value == "policy_requires_human"
    assert result["refund_request"] is None


@pytest.mark.parametrize("pick", ["ORD-000001", "none"])
def test_vague_reference_asks_which_order(seeded: Any, pick: str) -> None:
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    with make_deps(settings, service, main, classifier()) as deps:
        graph = build_graph(deps)
        config = {"configurable": {"thread_id": f"picker-{pick}"}}
        paused = graph.invoke(
            {
                "messages": [HumanMessage(content="Can I return what I bought last week?")],
                "customer_id": "CUST-0001",
            },
            config,
        )
        assert paused["__interrupt__"][0].value["type"] == "order_picker"
        result = graph.invoke(Command(resume=pick), config)
        if pick != "none":
            assert result["__interrupt__"][0].value["type"] == "refund_confirm"
            result = answer_card(graph, result, config, "decline")
    if pick == "none":
        assert result["handoff"].reason.value == "order_not_found"
        assert main.decision_calls == 0
    else:
        assert result["trace"][-3:] == ["refund_confirm", "eligibility_reply", "output_guard"]
        assert "ORD-000001" in result["answer"]
    assert request_count(service) == 0


@pytest.mark.parametrize(
    ("own_order", "switch"), [(False, True), (True, False)], ids=["general", "switched_off"]
)
def test_general_question_or_switch_off_stays_on_knowledge_path(
    seeded: Any, own_order: bool, switch: bool
) -> None:
    settings, service = seeded
    settings.planning.own_order_check = switch
    main = DecisionFake(responses=["unused"], decisions=[])
    with make_deps(settings, service, main, classifier(own_order=own_order)) as deps:
        result = ask(build_graph(deps), "How many days do I have to return an item?")
    assert result["own_order"] is False
    assert "retrieve" in result["trace"]
    assert "after_sales" not in result["trace"]
    assert main.decision_calls == 0


def test_own_order_flag_on_an_operational_intent_is_ignored(seeded: Any) -> None:
    settings, service = seeded
    order = service.get_order("ORD-000001", "CUST-0001")
    main = DecisionFake(responses=["unused"], decisions=[yes_decision(order)])
    fast = classifier(Intent.REFUND_REQUEST)
    with make_deps(settings, service, main, fast) as deps:
        graph = build_graph(deps)
        result = ask(graph, "I want a refund for ORD-000001")
        result = answer_card(graph, result, {"configurable": {"thread_id": "own-order"}})
    assert result["own_order"] is False
    assert fast.own_orders == [True]  # the check never ran
    assert result["trace"][-3:] == ["refund_confirm", "refund_act", "output_guard"]
    assert result["refund_request"]["order_id"] == "ORD-000001"


class BrokenModel:
    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        raise TimeoutError("fast model down")


def test_failed_check_keeps_the_knowledge_path() -> None:
    settings = Settings()
    classifier_node = Classifier(BrokenModel(), settings)  # type: ignore[arg-type]
    outcome = ClassificationOutcome(intent=Intent.POLICY_QUESTION, confidence=0.9)
    assert classifier_node._own_order(outcome, "Can I return ORD-000001?") is False


def test_route_and_reset() -> None:
    state = ConversationState(path=Path.KNOWLEDGE, own_order=True)
    assert route_by_path(state) == "after_sales"
    assert route_by_path(state.model_copy(update={"own_order": False})) == "retrieve"
    assert reset_turn()["own_order"] is False
