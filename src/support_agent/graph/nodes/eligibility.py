"""Decide-only reply for a policy question about the customer's own order (commit 38).

"Can I return what I bought last week?" asks for a rule, but the honest answer depends on the
order. The graph reuses the after-sales steps to find the order, read it from OrderService,
retrieve the policy through the gate, and run the checked refund decision. This node then
replies with that decision. It never creates a refund request: the customer only asked.
"""

from __future__ import annotations

from functools import cache
from typing import Any

import yaml
from langchain_core.messages import AIMessage

from support_agent.graph.handoff import PROMPTS, HandoffReason
from support_agent.graph.nodes.refund import PENDING_REPLY, RefundPath
from support_agent.graph.state import ConversationState

TEMPLATE_KEYS = frozenset({"eligible", "not_eligible", "eligible_next", "not_eligible_next"})


@cache
def templates() -> dict[str, str]:
    raw: Any = yaml.safe_load((PROMPTS / "eligibility_replies.yaml").read_text("utf-8"))
    if not isinstance(raw, dict) or set(raw) != TEMPLATE_KEYS:
        raise ValueError(f"eligibility_replies.yaml needs exactly {sorted(TEMPLATE_KEYS)}")
    return {str(key): str(value) for key, value in raw.items()}


class EligibilityReply:
    def __init__(self, refund: RefundPath) -> None:
        self.refund = refund

    def __call__(self, state: ConversationState) -> dict[str, Any]:
        if state.handoff is not None:
            return {}
        refund = self.refund
        if pending := refund._all_open_items_pending(state):
            return self._reply(state, PENDING_REPLY.format(items=", ".join(pending)), [])
        decision = refund._decision(state)
        order = refund._order_from_state(state)
        if decision is None or order is None or decision.eligible == "needs_human":
            return refund._handoff(
                state.model_copy(update={"trace": [*state.trace, "eligibility_reply"]}),
                HandoffReason.POLICY_REQUIRES_HUMAN,
            )
        text = templates()
        records = refund.citation_records(state, decision)
        notice = refund._historical_policy_notice(state, records)
        reasons = " ".join(decision.reasons)
        if decision.eligible == "yes":
            names = {item.item_id: f"{item.quantity} x {item.name}" for item in order.items}
            items = ", ".join(names[item_id] for item_id in decision.items if item_id in names)
            head = text["eligible"].format(order_id=order.order_id, items=items)
            tail = text["eligible_next"].format(order_id=order.order_id)
        else:
            head = text["not_eligible"].format(order_id=order.order_id)
            tail = text["not_eligible_next"]
        answer = f"{notice}{head} {reasons} {tail}".strip()
        return self._reply(state, answer, records)

    @staticmethod
    def _reply(state: ConversationState, answer: str, records: list[Any]) -> dict[str, Any]:
        return {
            "answer": answer,
            "citations": records,
            "messages": [AIMessage(content=answer)],
            "trace": [*state.trace, "eligibility_reply"],
        }
