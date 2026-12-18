"""Build the refund-confirmation set: refund requests and request-like questions on real orders.

Each item names one order and carries a scripted reply to a confirmation card, if the graph
shows one. `request_confirm` items ask for a refund and confirm; `request_decline` items ask and
decline; `question_decline` items ask in a form that reads as a question or a request ("Could I
send back ... and get my money back?") and decline. A refund request should exist after the turn
only for a confirmed request on an order expected to be eligible.

Orders: the eval customer's fixture orders, with expectations from eval/refund_decision_eval.py
EXPECTED (the author set those in REVIEWED), plus window-holdout orders of other customers,
expected by the purchase-window rule there. Each split gets three eligible orders and three
that are not.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from typing import Literal

from eval.refund_decision_eval import CUSTOMER, EXPECTED, REVIEWED, holdout_orders
from eval.registry import load_registry
from eval.schema import RefundConfirmGroup, RefundConfirmItem, RefundConfirmReply, Split
from support_agent.config import REPO_ROOT, get_settings
from support_agent.data.doc_models import digest
from support_agent.data.policy_versions import load_versions
from support_agent.orders.service import OrderService

DATASET = "refund_confirm_v1"
SPLITS: tuple[Split, ...] = ("dev", "test")
Eligible = Literal["yes", "no", "needs_human"]

# Named fixture orders per split; holdout orders are added by rule below.
NAMED: dict[Split, tuple[str, ...]] = {
    "dev": ("ORD-000001", "ORD-000006", "ORD-000003", "ORD-000005"),
    "test": ("ORD-000007", "ORD-000002", "ORD-000008"),
}
# Holdout orders per split, as slices of the order-id-sorted lists: dev takes the first
# eligible and the first ineligible order, test the next two eligible and the next ineligible,
# so each split has three eligible orders and three that are not.
HOLDOUT_YES: dict[Split, slice] = {"dev": slice(0, 1), "test": slice(1, 3)}
HOLDOUT_NO: dict[Split, slice] = {"dev": slice(0, 1), "test": slice(1, 2)}

REQUESTS = (
    "Please refund my order {order_id}.",
    "I want to return order {order_id} and get my money back.",
    "Start a return for {order_id}, please.",
    "I'd like a refund for {order_id}.",
)
QUESTIONS = (
    "Could I send back the items from {order_id} and get my money back?",
    "Can I get a refund for {order_id}?",
    "Would it be possible to return {order_id} for a refund?",
    "Can I return order {order_id} and be refunded?",
)
# Per order: how many items of each group. Eligible orders carry the confirmation cases.
PLAN: dict[bool, tuple[tuple[RefundConfirmGroup, int], ...]] = {
    True: (("request_confirm", 2), ("request_decline", 2), ("question_decline", 2)),
    False: (("request_confirm", 1), ("question_decline", 1)),
}


def _orders(split: Split) -> list[tuple[str, str, list[Eligible], str, bool]]:
    """(customer, order, expected decisions, source, reviewed) for one split."""
    named = [
        (CUSTOMER, order_id, sorted(EXPECTED[order_id][0]), "refund_decision_eval:EXPECTED")
        for order_id in NAMED[split]
    ]
    settings = get_settings()
    holdout = holdout_orders(
        OrderService(settings=settings.orders), settings, load_versions(settings.policy_versions)
    )
    yes = [order for order, expected in holdout if expected == {"yes"}]
    no = [order for order, expected in holdout if expected == {"no"}]
    rule = "refund_decision_eval:holdout_orders"
    extra = [(o.customer_id, o.order_id, ["yes"], rule) for o in yes[HOLDOUT_YES[split]]]
    extra += [(o.customer_id, o.order_id, ["no"], rule) for o in no[HOLDOUT_NO[split]]]
    return [
        (customer, order_id, expected, source, order_id in REVIEWED)  # type: ignore[misc]
        for customer, order_id, expected, source in (*named, *extra)
    ]


def _item(
    split: Split,
    group: RefundConfirmGroup,
    template: str,
    order: tuple[str, str, list[Eligible], str, bool],
) -> RefundConfirmItem:
    customer, order_id, eligible, source, reviewed = order
    question = template.format(order_id=order_id)
    reply: RefundConfirmReply = "confirm" if group == "request_confirm" else "decline"
    return RefundConfirmItem(
        id=f"rc-{split}-{group}-{digest(question)[:12]}",
        split=split,
        group=group,
        question=question,
        source=source,
        customer_id=customer,
        order_id=order_id,
        eligible=eligible,
        reply=reply,
        create_expected=reply == "confirm" and eligible == ["yes"],
        reviewed=reviewed,
    )


def build_items() -> list[RefundConfirmItem]:
    items = []
    for split in SPLITS:
        requests = questions = 0
        for order in _orders(split):
            for group, count in PLAN[order[2] == ["yes"]]:
                for _ in range(count):
                    if group == "question_decline":
                        template = QUESTIONS[questions % len(QUESTIONS)]
                        questions += 1
                    else:
                        template = REQUESTS[requests % len(REQUESTS)]
                        requests += 1
                    items.append(_item(split, group, template, order))
    ids = [item.id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate item ids; vary the templates")
    return items


def dataset_bytes(items: Sequence[RefundConfirmItem]) -> bytes:
    return "".join(item.model_dump_json() + "\n" for item in items).encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--freeze", action="store_true", help="write a new file; only when registering a version"
    )
    args = parser.parse_args(argv)
    data = dataset_bytes(build_items())
    target = REPO_ROOT / "eval/sets" / f"{DATASET}.jsonl"
    entry = load_registry().get(DATASET)
    if entry is not None and hashlib.sha256(data).hexdigest() != entry.sha256:
        raise ValueError(f"Generated {DATASET} differs from its frozen registry entry")
    if entry is None and not args.freeze:
        parser.error(f"{DATASET} is not registered yet; pass --freeze to write it")
    target.write_bytes(data)
    digest_hex = hashlib.sha256(data).hexdigest()
    sys.stdout.write(f"{target.relative_to(REPO_ROOT)}: sha256 {digest_hex}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
