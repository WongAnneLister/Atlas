"""Run the operational part of a split message after its knowledge parts were answered."""

from typing import Any

from support_agent.graph.intents import INTENT_TO_PATH
from support_agent.graph.state import ConversationState, PartReply


def start_operational(state: ConversationState) -> dict[str, Any]:
    """Keep the knowledge reply aside and hand the operational part to its own path.

    The operational path then sees a single request, exactly as if the customer had sent only
    that part. The output guard merges both replies before anything reaches the customer.
    """
    part = state.operational_part
    if part is None or part.intent is None:
        raise ValueError("No classified operational part to run")
    reply = PartReply(
        answer=state.answer,
        citations=list(state.citations),
        handoff=state.handoff,
        parts=list(state.parts),
        retrieval=list(state.retrieval),
    )
    return {
        "part_reply": reply,
        "operational_part": None,
        "rewritten_query": part.text,
        "intent": part.intent,
        "path": INTENT_TO_PATH[part.intent],
        "route_source": "whole",
        "parts": [],
        "answer": "",
        "citations": [],
        "handoff": None,
        "gate": None,
        "retrieval": [],
        "coverage": None,
        "grounding_drafts": [],
        "claims": None,
        "fallback_to_knowledge": False,
        "trace": [*state.trace, "operational_part"],
    }
