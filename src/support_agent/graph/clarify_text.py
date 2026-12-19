"""Reply texts and order facts for asking the customer back (commit 41)."""

from __future__ import annotations

from functools import cache
from typing import Any

import yaml

from support_agent.graph.handoff import PROMPTS
from support_agent.orders.models import Order

REPLIES = PROMPTS / "order_clarify_replies.yaml"
REPLY_KEYS = frozenset(
    {
        "not_found",
        "picker_prompt",
        "wrong_order_prompt",
        "another_order_prompt",
        "status_cancelled",
        "status_not_delivered",
        "status_refunded",
        "status_question",
    }
)


@cache
def clarify_replies() -> dict[str, str]:
    raw: Any = yaml.safe_load(REPLIES.read_text("utf-8"))
    if not isinstance(raw, dict) or set(raw) != REPLY_KEYS:
        raise ValueError(f"{REPLIES.name} needs exactly {sorted(REPLY_KEYS)}")
    return {str(key): " ".join(str(value).split()) for key, value in raw.items()}


def holds_category(order: Order, category: str | None) -> bool:
    return category is not None and any(item.category == category for item in order.items)
