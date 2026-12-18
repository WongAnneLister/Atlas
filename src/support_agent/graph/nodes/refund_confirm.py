"""Ask the customer before a refund request is created (commit 39).

The refund decision only says whether the order qualifies. A request-like question ("Could I
send back ... and get my money back?") can be classed as a refund request, and creating a
request is a write the customer may not have wanted. So when the checked decision is yes, this
node shows a confirmation card and waits. Only an explicit confirm lets `refund_act` write;
a decline ends with the decide-only eligibility reply.
"""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from support_agent.graph.nodes.refund import RefundPath
from support_agent.graph.state import ConversationState

CONFIRM_VALUES = frozenset({"confirm", "yes"})


class RefundConfirm:
    def __init__(self, refund: RefundPath) -> None:
        self.refund = refund

    def needed(self, state: ConversationState) -> bool:
        """A card only where `refund_act` would otherwise write a refund request."""
        refund = self.refund
        decision = refund._decision(state)
        return (
            refund.deps.settings.refund.confirm_before_request
            and state.handoff is None
            and decision is not None
            and decision.eligible == "yes"
            and refund._order_from_state(state) is not None
            and bool(state.refund_order_id and state.customer_id)
            and not refund._all_open_items_pending(state)
        )

    def __call__(self, state: ConversationState) -> dict[str, Any]:
        if not self.needed(state):
            return {}
        order = self.refund._order_from_state(state)
        decision = self.refund._decision(state)
        assert order is not None and decision is not None  # checked in needed()
        by_id = {item.item_id: item for item in order.items}
        answer = interrupt(
            {
                "type": "refund_confirm",
                "order_id": order.order_id,
                "items": [
                    {"item_id": i, "name": by_id[i].name, "quantity": by_id[i].quantity}
                    for i in decision.items
                    if i in by_id
                ],
            }
        )
        confirmed = isinstance(answer, str) and answer.strip().lower() in CONFIRM_VALUES
        return {"refund_confirmed": confirmed, "trace": [*state.trace, "refund_confirm"]}
