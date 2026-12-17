"""Merge the replies of a split message into one customer reply and at most one handoff.

A split message can produce two replies in one turn: the knowledge parts' reply (gated, cited)
and the operational part's reply (order tools, refund flow or complaint). The customer gets one
message. A handoff from either side survives, so no part is dropped without a word.
"""

import re

from support_agent.graph.handoff import (
    PROMPTS,
    HandoffPayload,
    HandoffReason,
    make_handoff,
    mark_parts_handed_off,
)
from support_agent.graph.intents import INTENT_TO_PATH, Path
from support_agent.graph.parts import QueryPart
from support_agent.graph.state import CitationRecord, ConversationState, PartReply
from support_agent.grounding.split import CITATION

_PARTIAL_HANDOFF = (PROMPTS / "partial_handoff.txt").read_text(encoding="utf-8").strip()
_NUMBER = re.compile(r"\[(\d+)\]")


def _names(parts: list[QueryPart]) -> str:
    return ", ".join(f"“{' '.join(CITATION.sub('', part.text).split())}”" for part in parts)


def _body_and_notice(answer: str, handoff: HandoffPayload | None) -> tuple[str, str | None]:
    """Split a reply into its answer text and the sentence that announces a handoff."""
    if handoff is None:
        return answer, None
    notice = handoff.customer_message
    if notice is None:
        return "", answer or None
    body = answer.removesuffix(notice).rstrip() if answer.endswith(notice) else answer
    return body, notice


def _knowledge_notice(reply: PartReply) -> str | None:
    """Name the handed-off knowledge parts; a generic handoff sentence would not say which."""
    _, notice = _body_and_notice(reply.answer, reply.handoff)
    handed_off = [part for part in reply.parts if part.handed_off]
    if reply.handoff is not None and reply.handoff.customer_message is None and handed_off:
        return _PARTIAL_HANDOFF.format(questions=_names(handed_off))
    return notice


def _renumber(
    answer: str, citations: list[CitationRecord], offset: int
) -> tuple[str, list[CitationRecord]]:
    if not offset or not citations:
        return answer, citations
    shifted = _NUMBER.sub(lambda match: f"[{int(match.group(1)) + offset}]", answer)
    return shifted, [
        citation.model_copy(update={"n": citation.n + offset}) for citation in citations
    ]


def merge_part_reply(state: ConversationState) -> ConversationState:
    """Join the kept knowledge reply with the operational reply of the same message."""
    reply = state.part_reply
    if reply is None:
        return state
    knowledge_body, _ = _body_and_notice(reply.answer, reply.handoff)
    knowledge_notice = _knowledge_notice(reply)
    # The refund decision or a tools fallback cites its own sources from [1]; shift them past
    # the kept ones. Nothing indexes the merged retrieval by number (output checks use chunk ids).
    offset = max((citation.n for citation in reply.citations), default=0)
    operational_answer, operational_citations = _renumber(
        state.answer, list(state.citations), offset
    )
    operational_body, operational_notice = _body_and_notice(operational_answer, state.handoff)

    body = "\n\n".join(text for text in (knowledge_body, operational_body) if text)
    notice = "\n\n".join(text for text in (knowledge_notice, operational_notice) if text) or None
    handoff = None
    primary = state.handoff or reply.handoff
    if primary is not None:
        knowledge_parts = [part for part in reply.parts if part.handed_off]
        handoff = primary.model_copy(
            update={
                # Without answer text the notice is the whole reply (see api/events.py).
                "customer_message": notice if body else None,
                "parts": [*knowledge_parts, *primary.parts]
                if primary is state.handoff
                else primary.parts,
            }
        )
    answer = f"{body}\n\n{notice}" if body and notice else body or notice or ""
    return state.model_copy(
        update={
            "answer": answer,
            "citations": [*reply.citations, *operational_citations],
            "retrieval": [*reply.retrieval, *state.retrieval],
            "handoff": handoff,
            "parts": reply.parts,
            # The knowledge parts took the part route; handoffs and records must list them.
            "route_source": "parts" if reply.parts else state.route_source,
            "part_reply": None,
        }
    )


def unattempted_knowledge_parts(state: ConversationState) -> list[QueryPart]:
    """Knowledge parts of a split message that fell back to one operational path."""
    if state.route_source != "whole" or len(state.parts) < 2:
        return []
    if state.path is None or state.path in (Path.KNOWLEDGE, Path.FIXED):
        return []
    if any(node in state.trace for node in ("retrieve", "retrieve_part")):
        return []
    return [
        part
        for part in state.parts
        if part.intent is not None
        and not part.classification_failed
        and INTENT_TO_PATH[part.intent] == Path.KNOWLEDGE
    ]


def name_unattempted_parts(state: ConversationState, parts: list[QueryPart]) -> ConversationState:
    """Hand off knowledge parts the operational path never attempted, by name."""
    handed_off = mark_parts_handed_off(parts, HandoffReason.UNSUPPORTED_PART)
    notice = _PARTIAL_HANDOFF.format(questions=_names(handed_off))
    marked = state.model_copy(update={"parts": handed_off, "route_source": "parts"})
    payload = make_handoff(marked, HandoffReason.UNSUPPORTED_PART, customer_message=notice)
    reply = PartReply(answer=notice, handoff=payload["handoff"], parts=handed_off)
    merged = merge_part_reply(state.model_copy(update={"part_reply": reply}))
    # The message itself took the whole route; only its handoff lists the parts.
    return merged.model_copy(update={"route_source": state.route_source})
