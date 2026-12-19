"""Build the order-clarification set: refund questions with the wrong product or order in mind.

All items are for the eval customer CUST-0001 and its seeded orders. Groups:
- `product_absent`: the customer names a product the store does not sell (a desk). A good turn
  asks back; it reads no order and hands off nothing.
- `product_vague`: the customer names a product it did buy, without an order id. The decision
  must be read on an order that holds that product.
- `product_wrong_order`: the customer names a product and an order that does not hold it.
- `status_switch`: a vague question; the customer picks an order that is not delivered
  (cancelled, shipped, in transit, pending), then says it meant another one.
- `status_keep`: the same, but the customer keeps the picked order.
- `control`: questions that need no clarification; they must not get one.

The items are agent-authored. The builder checks every order fact (owner, status, categories)
against the seeded orders database, so a changed seed fails the build instead of the labels.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from typing import Any

from eval.registry import load_registry
from eval.schema import OrderClarifyItem, Split
from support_agent.config import REPO_ROOT, get_settings
from support_agent.data.doc_models import digest
from support_agent.orders.models import Order
from support_agent.orders.service import OrderService

DATASET = "order_clarify_v1"
CUSTOMER = "CUST-0001"
SOURCE = "agent-authored; order facts checked against the seeded orders database"
# Orders are scanned up to this many for the matching-order lists; CUST-0001 has fewer.
SCAN_LIMIT = 100
DELIVERED = frozenset({"delivered", "partially_refunded"})

# (group, question, product, category, pick, status_reply, second_pick, expected_order)
Row = tuple[str, str, str | None, str | None, str, str | None, str | None, str | None]
ROWS: dict[Split, tuple[Row, ...]] = {
    "dev": (
        (
            "product_absent",
            "I bought a desk last week, can I return it?",
            "desk",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_absent",
            "Can I send back the sofa I ordered?",
            "sofa",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_absent",
            "My running shoes don't fit. Can I return them?",
            "running shoes",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_absent",
            "I'd like a refund for the phone case I bought.",
            "phone case",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_vague",
            "Can I still return the headphones I bought?",
            "headphones",
            "headphones",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_vague",
            "Is the monitor I ordered still refundable?",
            "monitor",
            "monitors",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_vague",
            "Can I return the air fryer I bought recently?",
            "air fryer",
            "air_fryers",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_wrong_order",
            "Can I return the monitor from ORD-000001?",
            "monitor",
            "monitors",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_wrong_order",
            "Are the headphones in order ORD-000005 still returnable?",
            "headphones",
            "headphones",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_wrong_order",
            "I want a refund for the hair dryer in ORD-000003.",
            "hair dryer",
            "hair_dryers",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "status_switch",
            "Can I return what I bought last week?",
            None,
            None,
            "ORD-000115",
            "another",
            "ORD-000006",
            "ORD-000006",
        ),
        (
            "status_switch",
            "Can I still return my recent order?",
            None,
            None,
            "ORD-000013",
            "another",
            "ORD-000005",
            "ORD-000005",
        ),
        (
            "status_keep",
            "Is my last purchase still refundable?",
            None,
            None,
            "ORD-000012",
            "this_order",
            None,
            "ORD-000012",
        ),
        (
            "control",
            "Can I return what I bought a few weeks ago?",
            None,
            None,
            "ORD-000006",
            None,
            None,
            "ORD-000006",
        ),
        (
            "control",
            "Can I return the air fryer from ORD-000001?",
            None,
            None,
            "first",
            None,
            None,
            "ORD-000001",
        ),
        (
            "control",
            "Is order ORD-000003 still eligible for a refund?",
            None,
            None,
            "first",
            None,
            None,
            "ORD-000003",
        ),
    ),
    "test": (
        (
            "product_absent",
            "I bought a bike last month and want to return it.",
            "bike",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_absent",
            "Can I get my money back for the coffee table I bought?",
            "coffee table",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_absent",
            "Is it too late to return my winter jacket?",
            "winter jacket",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_absent",
            "Can I still send back the office chair from my last order?",
            "office chair",
            None,
            "first",
            None,
            None,
            None,
        ),
        (
            "product_vague",
            "Can I return the hair dryer I bought last week?",
            "hair dryer",
            "hair_dryers",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_vague",
            "Could I send back my headphones for a refund?",
            "headphones",
            "headphones",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_vague",
            "Is the air fryer I ordered still eligible for a return?",
            "air fryer",
            "air_fryers",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_wrong_order",
            "Can I return the headphones from ORD-000003?",
            "headphones",
            "headphones",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_wrong_order",
            "Is the monitor in ORD-000002 still returnable?",
            "monitor",
            "monitors",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "product_wrong_order",
            "I'd like to return the air fryer from order ORD-000004.",
            "air fryer",
            "air_fryers",
            "first",
            "this_order",
            None,
            None,
        ),
        (
            "status_switch",
            "Can I return the stuff from my last order?",
            None,
            None,
            "ORD-000012",
            "another",
            "ORD-000004",
            "ORD-000004",
        ),
        (
            "status_switch",
            "Am I still allowed to send back what I ordered?",
            None,
            None,
            "ORD-000115",
            "another",
            "ORD-000002",
            "ORD-000002",
        ),
        (
            "status_keep",
            "Can I still get a refund on something I bought recently?",
            None,
            None,
            "ORD-000013",
            "this_order",
            None,
            "ORD-000013",
        ),
        (
            "control",
            "Is my recent purchase still refundable?",
            None,
            None,
            "ORD-000002",
            None,
            None,
            "ORD-000002",
        ),
        (
            "control",
            "Can I return the monitor from ORD-000003?",
            None,
            None,
            "first",
            None,
            None,
            "ORD-000003",
        ),
        (
            "control",
            "Am I still within the return window for order ORD-000004?",
            None,
            None,
            "first",
            None,
            None,
            "ORD-000004",
        ),
    ),
}


def _orders() -> dict[str, Order]:
    service = OrderService(settings=get_settings().orders)
    return {o.order_id: o for o in service.list_recent_orders(CUSTOMER, SCAN_LIMIT)}


def _categories(order: Order) -> set[str]:
    return {item.category for item in order.items}


def _check(row: Row, orders: dict[str, Order]) -> None:
    group, question, _, category, pick, _, second, expected = row
    named = [o for o in orders if o in question]
    if group == "product_wrong_order":
        assert len(named) == 1 and category not in _categories(orders[named[0]]), question
    if group in {"status_switch", "status_keep"}:
        assert orders[pick].status.value not in DELIVERED, question
    if second is not None:
        assert orders[second].status.value in DELIVERED, question
    if group == "control" and expected is not None:
        assert orders[expected].status.value in DELIVERED, question


def build_items() -> list[OrderClarifyItem]:
    orders = _orders()
    sold = {category for order in orders.values() for category in _categories(order)}
    items = []
    for split, rows in ROWS.items():
        for row in rows:
            _check(row, orders)
            group, question, product, category, pick, reply, second, expected = row
            assert category is None or category in sold, question
            fields: dict[str, Any] = {
                "id": f"oc-{split}-{group}-{digest(question)[:12]}",
                "split": split,
                "group": group,
                "question": question,
                "source": SOURCE,
                "customer_id": CUSTOMER,
                "product": product,
                "category": category,
                "matching_orders": sorted(
                    o for o, order in orders.items() if category in _categories(order)
                )
                if category
                else [],
                "pick": pick,
                "status_reply": reply,
                "second_pick": second,
                "expect": "clarify"
                if group == "product_absent"
                else "matching_order"
                if category
                else "order",
                "expected_order": expected,
            }
            items.append(OrderClarifyItem.model_validate(fields))
    ids = [item.id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate item ids")
    return items


def dataset_bytes(items: Sequence[OrderClarifyItem]) -> bytes:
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
    sys.stdout.write(
        f"{target.relative_to(REPO_ROOT)}: sha256 {hashlib.sha256(data).hexdigest()}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
