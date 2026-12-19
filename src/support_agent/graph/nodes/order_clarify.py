"""Ask the customer back when the named product or the picked order looks wrong (commit 41).

Two checks on the after-sales path, both made of order facts only:

- `ProductCheck` (the `after_sales` entry node) asks one fast call which product the customer
  names. A product in none of the customer's orders ("I bought a desk", in a store that sells
  hair dryers) gets a clarifying reply instead of an order picker; the picker later lists only
  orders that hold the product. On any failure the turn goes on as before.
- `StatusCheck` (after `refund_load`) runs when the order came from the picker and its status
  is one a delivery window cannot judge (cancelled, not yet delivered, fully refunded). A card
  asks whether the customer meant another order. Keeping it goes on to the policy check, which
  still hands off when no source covers the status; another order is loaded instead.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from support_agent.graph.clarify_text import clarify_replies, holds_category
from support_agent.graph.handoff import PROMPTS
from support_agent.graph.nodes.refund import RefundPath
from support_agent.graph.state import ConversationState
from support_agent.orders.models import Order

logger = logging.getLogger(__name__)

PROMPT = PROMPTS / "product_mention.md"
ANOTHER = "another"


class ProductMention(BaseModel):
    product: str | None = Field(
        default=None, description="The product the customer names, or null."
    )
    category: str | None = Field(
        default=None, description="Its category, copied from the list, or null."
    )


def category_label(category: str) -> str:
    return category.replace("_", " ")


def catalog_text(categories: list[str]) -> str:
    labels = [category_label(category) for category in categories]
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]


class ProductCheck:
    """Entry node of the after-sales path; it always records `after_sales` in the trace."""

    def __init__(self, refund: RefundPath) -> None:
        self.refund = refund
        self.prompt = PROMPT.read_text(encoding="utf-8")

    def __call__(self, state: ConversationState) -> dict[str, Any]:
        trace = [*state.trace, "after_sales"]
        settings = self.refund.deps.settings.refund
        if not settings.product_check or not state.customer_id:
            return {"trace": trace}
        try:
            service = self.refund.deps.guarded_orders()
            categories = service.product_categories()
            mention = self._mention(state, categories)
            if mention is None:
                return {"trace": trace}
            orders = service.list_recent_orders(state.customer_id, settings.product_scan_limit)
        except Exception as error:
            # Fail open: without the check the turn is what it was before commit 41.
            logger.warning("Product check failed: %s", type(error).__name__)
            return {"trace": trace}
        product = mention.model_dump()
        if any(holds_category(order, mention.category) for order in orders):
            return {"refund_product": product, "trace": trace}
        answer = clarify_replies()["not_found"].format(
            product=mention.product, categories=catalog_text(categories)
        )
        return {
            "refund_product": product,
            "answer": answer,
            "citations": [],
            "messages": [AIMessage(content=answer)],
            "trace": [*trace, "order_clarify"],
        }

    def _mention(self, state: ConversationState, categories: list[str]) -> ProductMention | None:
        if not categories:
            return None
        query = state.rewritten_query or ""
        user_text = f"Store categories: {', '.join(categories)}\nCustomer message: {query}"
        models = self.refund.deps.models
        built = models.context_builder().build(
            "product_mention", task_prompt=self.prompt, user_text=user_text
        )
        parsed, _ = models.structured("product_mention", "fast", ProductMention, built)
        found = parsed.value
        product = (found.product or "").strip()
        if not product:
            return None
        category = found.category if found.category in categories else None
        return ProductMention(product=product, category=category)


def route_product_check(state: ConversationState) -> str:
    return "output_guard" if "order_clarify" in state.trace[-1:] else "refund_identify"


def status_text(order: Order) -> str:
    texts = clarify_replies()
    status = order.status.value
    key = (
        "status_cancelled"
        if status == "cancelled"
        else "status_refunded"
        if status == "refunded"
        else "status_not_delivered"
    )
    return f"{texts[key].format(order_id=order.order_id)} {texts['status_question']}"


class StatusCheck:
    def __init__(self, refund: RefundPath) -> None:
        self.refund = refund

    def needed(self, state: ConversationState, order: Order | None) -> bool:
        settings = self.refund.deps.settings.refund
        return (
            settings.status_check
            and state.handoff is None
            and order is not None
            and bool(state.refund_candidates)  # the order came from the picker
            and order.status.value in settings.status_check_statuses
            and state.refund_status_confirmed != order.order_id
        )

    def __call__(self, state: ConversationState) -> dict[str, Any]:
        order = self.refund._order_from_state(state)
        if not self.needed(state, order):
            return {}
        assert order is not None  # checked in needed()
        trace = [*state.trace, "refund_status_check"]
        answer = interrupt(
            {
                "type": "order_status_check",
                "order_id": order.order_id,
                "status": order.status.value,
                "prompt": status_text(order),
            }
        )
        keep = {"refund_status_confirmed": order.order_id, "trace": trace}
        if not isinstance(answer, str) or answer.strip().lower() != ANOTHER:
            return keep  # "this_order", or any other answer: the picked order stands
        choices = [c for c in state.refund_candidates if c["order_id"] != order.order_id]
        selected = self.refund.ask_order(choices, clarify_replies()["another_order_prompt"])
        picked = self.refund.picked_order(state, selected, state.refund_candidates)
        if isinstance(picked, dict):  # "none of these", or no order of this customer
            return {**picked, "trace": [*trace, "handoff"]}
        if picked == order.order_id:
            return keep
        return {"refund_order_id": picked, "order_context": None, "trace": trace}


def route_status_check(state: ConversationState) -> str:
    if state.handoff is not None:
        return "output_guard"
    return "refund_load" if state.order_context is None else "refund_retrieve"
