"""Build the local mixed benchmark: one operational request plus one eval_v1 knowledge question."""

from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
from collections.abc import Sequence
from random import Random

from eval.build_multipart import SOURCE_GROUPS, make_part
from eval.common import load_items
from eval.registry import file_hash, load_registry
from eval.schema import EvalItem, MixedItem, OperationalIntent, OperationalPart, Split
from support_agent.config import REPO_ROOT, Settings, get_settings
from support_agent.data.doc_models import digest
from support_agent.db.engine import sqlite_path

DATASET = "multipart_mixed_v1"
SEED = 37
SPLITS: tuple[Split, ...] = ("dev", "test")
ANSWERABLE_PER_INTENT = 4
NO_ANSWER_PER_INTENT = 2
JOINER = " Also: "

# Two fixed phrasings per intent; {order_id} is a real order of the eval customer.
TEMPLATES: dict[OperationalIntent, tuple[str, str]] = {
    "order_status": ("Where is my order {order_id}?", "What is the status of order {order_id}?"),
    "shipping_delivery": (
        "When will my order {order_id} be delivered?",
        "Can you track the delivery of order {order_id}?",
    ),
    "refund_request": (
        "I want a refund for order {order_id}.",
        "Please refund my order {order_id}.",
    ),
    "return_exchange": (
        "I want to return the items in order {order_id}.",
        "Please arrange a return for order {order_id}.",
    ),
    "complaint": (
        "I'm really unhappy with how my order {order_id} was handled.",
        "Your service on order {order_id} has been terrible and I'm upset.",
    ),
}
# Order states that make each request meaningful for the seeded demo data.
ORDER_STATES: dict[OperationalIntent, tuple[str, ...]] = {
    "order_status": ("shipped", "in_transit"),
    "shipping_delivery": ("shipped", "in_transit"),
    "refund_request": ("delivered",),
    "return_exchange": ("delivered",),
    "complaint": ("delivered", "shipped", "in_transit"),
}


def customer_orders(settings: Settings, customer_id: str) -> dict[str, list[str]]:
    """Order ids of one customer grouped by status, read from the seeded SQLite file."""
    with sqlite3.connect(sqlite_path(settings)) as connection:
        rows = connection.execute(
            "SELECT order_id, status FROM orders WHERE customer_id = ? ORDER BY order_id",
            (customer_id,),
        ).fetchall()
    grouped: dict[str, list[str]] = {}
    for order_id, status in rows:
        grouped.setdefault(status, []).append(order_id)
    return grouped


def make_item(
    split: Split,
    intent: OperationalIntent,
    knowledge: EvalItem,
    order_id: str,
    template: str,
    knowledge_first: bool,
) -> MixedItem:
    operational = OperationalPart(
        text=template.format(order_id=order_id), intent=intent, order_id=order_id
    )
    part = make_part(knowledge)
    first, second = (
        (part.text, operational.text) if knowledge_first else (operational.text, part.text)
    )
    key = digest(knowledge.id + "\n" + operational.text)[:16]
    return MixedItem(
        id=f"mx-{split}-{intent}-{key}",
        split=split,
        group=intent,
        question=f"{first}{JOINER}{second}",
        source="eval_v1:mixed_template",
        operational=operational,
        knowledge=part,
        knowledge_first=knowledge_first,
    )


def build_items(source: Sequence[EvalItem], orders: dict[str, list[str]]) -> list[MixedItem]:
    if len({item.id for item in source}) != len(source):
        raise ValueError("eval_v1 contains duplicate source item IDs")
    ordered = sorted(source, key=lambda item: item.id)
    items: list[MixedItem] = []
    for split in SPLITS:
        rng = Random(f"{SEED}:{split}")
        answerable = [
            item
            for item in ordered
            if item.split == split and item.group in SOURCE_GROUPS and len(item.gold_sections) == 1
        ]
        absent = [item for item in ordered if item.split == split and item.group == "no_answer"]
        need_answerable = ANSWERABLE_PER_INTENT * len(TEMPLATES)
        need_absent = NO_ANSWER_PER_INTENT * len(TEMPLATES)
        if len(answerable) < need_answerable or len(absent) < need_absent:
            raise ValueError(f"{split} has too few eval_v1 questions for the mixed set")
        # Each knowledge question is used once per split.
        answerable_pool = iter(rng.sample(answerable, need_answerable))
        absent_pool = iter(rng.sample(absent, need_absent))
        for intent, templates in TEMPLATES.items():
            candidates = [o for state in ORDER_STATES[intent] for o in orders.get(state, [])]
            if not candidates:
                raise ValueError(f"No order fits {intent}")
            knowledge = [
                *(next(answerable_pool) for _ in range(ANSWERABLE_PER_INTENT)),
                *(next(absent_pool) for _ in range(NO_ANSWER_PER_INTENT)),
            ]
            for index, question in enumerate(knowledge):
                items.append(
                    make_item(
                        split,
                        intent,
                        question,
                        rng.choice(candidates),
                        templates[index % 2],
                        knowledge_first=index % 2 == 1,
                    )
                )
    return items


def dataset_bytes(items: Sequence[MixedItem]) -> bytes:
    return "".join(item.model_dump_json() + "\n" for item in items).encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--freeze", action="store_true", help="write a new file; only when registering a version"
    )
    args = parser.parse_args(argv)
    registry = load_registry()
    v1 = registry["eval_v1"]
    source = REPO_ROOT / v1.path
    if file_hash(source) != v1.sha256:
        raise ValueError("eval_v1 differs from its frozen registry entry")
    settings = get_settings()
    data = dataset_bytes(
        build_items(load_items(source), customer_orders(settings, settings.evaluation.customer_id))
    )
    target = REPO_ROOT / "eval/sets" / f"{DATASET}.jsonl"
    entry = registry.get(DATASET)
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
