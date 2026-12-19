"""Commit 37: one operational part and the knowledge parts of one message each take their path."""

from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from tests.test_query_planning_graph import (
    MULTIPART_TRACE,
    RETURNS,
    Retriever,
    chunk,
    supported,
)

from support_agent.config import Settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.graph.handoff import HandoffReason
from support_agent.graph.intents import Intent, Path
from support_agent.graph.parts import QueryPart
from support_agent.graph.reply_merge import merge_part_reply
from support_agent.graph.state import CitationRecord, ConversationState, PartReply
from support_agent.reliability.structured import ParsedResponse

COMPLAINT = "Your courier was rude to me."
REFUND = "I want a refund for my broken kettle."
ORDER = "Where is my order?"
ACK = "That sounds frustrating."


def run_graph(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    parts: list[str],
    intents: dict[str, Intent],
    retriever: Retriever,
    *,
    answer: list[dict[str, Any]] | None = None,
    service: Any = None,
    resume: str | None = None,
) -> tuple[dict[str, Any], list[tuple[str, str]], dict[str, Any] | None]:
    """Run one split message; with resume, also answer the first interrupt."""
    calls: list[tuple[str, str]] = []
    question = " Also, ".join(parts)

    def structured(site, role, schema, messages, **kwargs):
        text = messages[-1].content
        calls.append((site, text))
        if site == "plan":
            value = {
                "is_multi_part": True,
                "parts": [{"text": part, "key_terms": [part.split()[0]]} for part in parts],
            }
        elif site == "classify":
            value = {"intent": intents[text], "confidence": 0.98}
        else:
            assert site == "answer" and answer is not None
            value = {"parts": answer}
        return ParsedResponse(schema.model_validate(value), "fixture"), None

    def invoke(site, role, messages):
        calls.append((site, messages[-1].content))
        assert site == "complaint"
        from langchain_core.messages import AIMessage

        return AIMessage(content=ACK), None

    settings.gate.threshold = 0.3
    settings.grounding.enabled = False
    config = {"configurable": {"thread_id": "mixed-graph"}}
    with GraphDeps(settings, retriever=retriever, order_service=service) as deps:
        monkeypatch.setattr(deps.models, "structured", structured)
        monkeypatch.setattr(deps.models, "invoke", invoke)
        graph = build_graph(deps)
        state: dict[str, Any] = {"messages": [HumanMessage(content=question)]}
        if service is not None:
            state["customer_id"] = "CUST-0001"
        first = graph.invoke(state, config)
        resumed = graph.invoke(Command(resume=resume), config) if resume is not None else None
    return first, calls, resumed


def test_complaint_part_runs_its_path_after_the_answered_knowledge_part(monkeypatch):
    source = chunk()
    retriever = Retriever({RETURNS: [source]})
    result, calls, _ = run_graph(
        monkeypatch,
        Settings(),
        [RETURNS, COMPLAINT],
        {RETURNS: Intent.POLICY_QUESTION, COMPLAINT: Intent.COMPLAINT},
        retriever,
        answer=[supported(RETURNS, source)],
    )
    assert result["trace"] == [
        *MULTIPART_TRACE,
        "answer",
        "operational_part",
        "complaint",
        "output_guard",
    ]
    # The complaint model sees only the complaint, never the whole message.
    assert ("complaint", COMPLAINT) in calls
    assert {text for text, _ in retriever.calls} == {RETURNS}
    assert result["path"] == Path.COMPLAINT
    # Records and guardrail handoffs read the parts only when the route says so.
    assert result["route_source"] == "parts"
    assert result["citations"][0]["section_id"] == source.section_id
    handoff = result["handoff"]
    assert handoff.reason == HandoffReason.COMPLAINT
    # The answer streams as tokens, and the handoff notice follows it.
    assert result["answer"].startswith(source.text)
    assert result["answer"].endswith(f"\n\n{handoff.customer_message}")
    assert handoff.customer_message.startswith(ACK)
    assert result["part_reply"] is None
    assert result["operational_part"] is None
    assert [part.text for part in result["parts"]] == [RETURNS]


def test_failed_knowledge_part_is_named_in_the_operational_handoff(monkeypatch):
    result, _, _ = run_graph(
        monkeypatch,
        Settings(),
        [COMPLAINT, RETURNS],
        {RETURNS: Intent.POLICY_QUESTION, COMPLAINT: Intent.COMPLAINT},
        Retriever({}),
    )
    assert result["trace"] == [
        *MULTIPART_TRACE,
        "handoff",
        "operational_part",
        "complaint",
        "output_guard",
    ]
    assert not result["citations"]
    handoff = result["handoff"]
    # One handoff, led by the operational reason, still lists the knowledge part.
    assert handoff.reason == HandoffReason.COMPLAINT
    assert [(part.text, part.handed_off) for part in handoff.parts] == [(RETURNS, True)]
    assert RETURNS in result["answer"]
    assert ACK in result["answer"]


def test_refund_part_still_runs_the_after_sales_flow(monkeypatch, seeded):
    settings, service = seeded
    source = chunk()
    retriever = Retriever({RETURNS: [source]})
    result, _, resumed = run_graph(
        monkeypatch,
        settings,
        [RETURNS, REFUND],
        {RETURNS: Intent.POLICY_QUESTION, REFUND: Intent.REFUND_REQUEST},
        retriever,
        answer=[supported(RETURNS, source)],
        service=service,
        resume="none",
    )
    # The picker interrupt pauses inside after_sales, before that node is recorded.
    # The after-sales entry node (product check, commit 41) runs before the picker.
    assert result["trace"][-3:] == ["answer", "operational_part", "after_sales"]
    assert result["__interrupt__"][0].value["type"] == "order_picker"
    assert result["rewritten_query"] == REFUND
    assert result["part_reply"].citations[0].section_id == source.section_id
    # After the order picker, the kept knowledge answer is merged into the final reply.
    assert resumed is not None
    assert "after_sales" in resumed["trace"]
    assert resumed["trace"][-1] == "output_guard"
    assert resumed["answer"].startswith(source.text)
    assert resumed["citations"][0]["section_id"] == source.section_id
    assert resumed["part_reply"] is None
    assert [(part.text, part.answered) for part in resumed["parts"]] == [(RETURNS, True)]
    assert resumed["route_source"] == "parts"


@pytest.mark.parametrize("enabled", [True, False])
def test_unattempted_knowledge_part_is_listed_not_dropped(monkeypatch, enabled):
    """Two operational parts keep the whole route; the knowledge part is handed off by name."""
    settings = Settings()
    settings.planning.operational_parts = enabled
    retriever = Retriever({})
    whole = " Also, ".join([COMPLAINT, ORDER, RETURNS])
    result, _, _ = run_graph(
        monkeypatch,
        settings,
        [COMPLAINT, ORDER, RETURNS],
        {
            RETURNS: Intent.POLICY_QUESTION,
            COMPLAINT: Intent.COMPLAINT,
            ORDER: Intent.ORDER_STATUS,
            whole: Intent.COMPLAINT,
        },
        retriever,
    )
    assert result["trace"][-2:] == ["complaint", "output_guard"]
    assert "retrieve_part" not in result["trace"]
    assert not retriever.calls
    handoff = result["handoff"]
    assert handoff.reason == HandoffReason.COMPLAINT
    listed = [part.text for part in handoff.parts if part.handed_off]
    if enabled:
        assert listed == [RETURNS]
        assert RETURNS in result["answer"]
    else:
        assert listed == []
        assert RETURNS not in result["answer"]


def test_merge_renumbers_operational_citations_after_the_kept_ones():
    kept = chunk("kept")
    extra = chunk("extra")
    reply = PartReply(
        answer="Kept answer [1].",
        citations=[
            CitationRecord(n=1, chunk_id="kept", section_id=kept.section_id, heading_path="R")
        ],
        parts=[QueryPart(text=RETURNS, intent=Intent.POLICY_QUESTION, answered=True)],
        retrieval=[kept],
    )
    state = ConversationState(
        answer="Fallback answer [1].",
        citations=[
            CitationRecord(n=1, chunk_id="extra", section_id=extra.section_id, heading_path="R")
        ],
        retrieval=[extra],
        part_reply=reply,
    )
    merged = merge_part_reply(state)
    assert merged.answer == "Kept answer [1].\n\nFallback answer [2]."
    assert [(c.n, c.chunk_id) for c in merged.citations] == [(1, "kept"), (2, "extra")]
    assert [c.chunk_id for c in merged.retrieval] == ["kept", "extra"]
    assert merged.handoff is None
    assert merged.part_reply is None


def test_merge_keeps_operational_numbers_when_nothing_was_kept_cited():
    reply = PartReply(
        answer="A human agent will answer your other question.",
        parts=[QueryPart(text=RETURNS, intent=Intent.POLICY_QUESTION, handed_off=True)],
        retrieval=[chunk("unused")],
    )
    state = ConversationState(
        answer="Outside the return window [1].",
        citations=[CitationRecord(n=1, chunk_id="r", section_id="returns.r", heading_path="R")],
        part_reply=reply,
    )
    merged = merge_part_reply(state)
    assert "Outside the return window [1]." in merged.answer
    assert [c.n for c in merged.citations] == [1]
