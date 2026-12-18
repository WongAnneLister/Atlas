"""Build the own-order eligibility set: "can I return my order?" questions plus policy controls.

Own-order items ask whether a rule applies to one of the eval customer's real orders, either by
order id (explicit) or by a vague reference that needs the order picker (picker, picker_none).
Their expected outcomes come from the fixture-order expectations in eval/refund_decision_eval.py:
the author set four of them (REVIEWED there); the rest are agent-authored from the policy text.
Controls are general return and refund questions from eval_v1 with their gold sections; they must
stay on the knowledge path.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Sequence
from random import Random

from eval.common import load_items
from eval.refund_decision_eval import EXPECTED, REVIEWED
from eval.registry import file_hash, load_registry
from eval.schema import EvalItem, OwnOrderItem, OwnOrderOutcome, Split
from support_agent.config import REPO_ROOT
from support_agent.data.doc_models import digest

DATASET = "own_order_v1"
SEED = 38
SPLITS: tuple[Split, ...] = ("dev", "test")
CONTROLS_PER_SPLIT = 6
CONTROL_GROUPS = frozenset({"basic_policy", "colloquial"})
CONTROL_TOPIC = re.compile(r"\b(return|refund|exchange)", re.IGNORECASE)
OUTCOME = {"yes": "yes", "no": "no", "needs_human": "handoff"}

EXPLICIT_TEMPLATES = (
    "Can I still return my order {order_id}?",
    "Is order {order_id} still eligible for a refund?",
    "Am I still within the return window for order {order_id}?",
    "Could I send back the items from {order_id} and get my money back?",
)
PICKER_TEMPLATES = (
    "Can I return the thing I bought last week?",
    "Is my recent purchase still refundable?",
    "Am I still allowed to send back what I ordered a few days ago?",
    "Can I still get a refund on something I bought recently?",
    "Could I return the stuff from my last order?",
    "Is it too late to return what I bought last month?",
)
# The scripted picker answers: four real orders and two "none" per split.
PICKS: dict[Split, tuple[str, ...]] = {
    "dev": ("ORD-000001", "ORD-000003", "ORD-000005", "ORD-000006", "none", "none"),
    "test": ("ORD-000002", "ORD-000004", "ORD-000007", "ORD-000008", "none", "none"),
}


def expected_for(order_id: str) -> list[OwnOrderOutcome]:
    outcomes: set[OwnOrderOutcome] = {OUTCOME[value] for value in EXPECTED[order_id][0]}  # type: ignore[misc]
    return sorted(outcomes)


def _item_id(split: Split, group: str, text: str) -> str:
    return f"oo-{split}-{group}-{digest(text)[:12]}"


def explicit_items(split: Split) -> list[OwnOrderItem]:
    offset = 0 if split == "dev" else len(EXPLICIT_TEMPLATES) // 2
    items = []
    for index, order_id in enumerate(sorted(EXPECTED)):
        template = EXPLICIT_TEMPLATES[(index + offset) % len(EXPLICIT_TEMPLATES)]
        question = template.format(order_id=order_id)
        items.append(
            OwnOrderItem(
                id=_item_id(split, "explicit", question),
                split=split,
                group="explicit",
                question=question,
                source="refund_decision_eval:EXPECTED",
                order_id=order_id,
                expected=expected_for(order_id),
                reviewed=order_id in REVIEWED,
            )
        )
    return items


def picker_items(split: Split) -> list[OwnOrderItem]:
    items = []
    for template, pick in zip(PICKER_TEMPLATES, PICKS[split], strict=True):
        none = pick == "none"
        items.append(
            OwnOrderItem(
                id=_item_id(split, "picker_none" if none else "picker", f"{template}\n{pick}"),
                split=split,
                group="picker_none" if none else "picker",
                question=template,
                source="own_order_template" if none else "refund_decision_eval:EXPECTED",
                order_id=None if none else pick,
                pick=pick,
                expected=["handoff"] if none else expected_for(pick),
                reviewed=not none and pick in REVIEWED,
            )
        )
    return items


def control_items(source: Sequence[EvalItem], split: Split) -> list[OwnOrderItem]:
    pool = sorted(
        (
            item
            for item in source
            if item.split == split
            and item.answerable
            and item.group in CONTROL_GROUPS
            and CONTROL_TOPIC.search(item.question)
        ),
        key=lambda item: item.id,
    )
    if len(pool) < CONTROLS_PER_SPLIT:
        raise ValueError(f"{split} has too few eval_v1 return questions for controls")
    chosen = Random(f"{SEED}:{split}").sample(pool, CONTROLS_PER_SPLIT)
    return [
        OwnOrderItem(
            id=_item_id(split, "control", item.id),
            split=split,
            group="control",
            question=item.question,
            source=f"eval_v1:{item.id}",
            gold_sections=list(item.gold_sections),
            reviewed=item.reviewed,
        )
        for item in sorted(chosen, key=lambda item: item.id)
    ]


def build_items(source: Sequence[EvalItem]) -> list[OwnOrderItem]:
    return [
        item
        for split in SPLITS
        for item in (*explicit_items(split), *picker_items(split), *control_items(source, split))
    ]


def dataset_bytes(items: Sequence[OwnOrderItem]) -> bytes:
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
    data = dataset_bytes(build_items(load_items(source)))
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
