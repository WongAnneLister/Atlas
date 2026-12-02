"""Deterministic multi-turn Atlas workloads built through ContextBuilder + compact_history."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from support_agent.config import get_settings
from support_agent.context.builder import ContextBuilder
from support_agent.context.settings import ContextStrategy
from support_agent.graph.handoff import PROMPTS
from support_agent.graph.model_data import source_blocks
from support_agent.memory.short_term.compaction import SummaryBlock, compact_history
from support_agent.retrieval.types import RetrievedChunk

STRATEGIES: tuple[ContextStrategy, ...] = ("sliding", "rolling", "chunked", "chunked_nocache")
OPT_ARMS: tuple[str, ...] = (
    "item1_answer_legacy",
    "item1_answer_prefix",
    "item2_l4_heavy",
    "item2_l0_l1_hoisted",
)
_ARM_CODE: dict[str, str] = {
    "sliding": "SLD",
    "rolling": "ROL",
    "chunked": "CHK",
    "chunked_nocache": "NOC",
    "item1_answer_legacy": "I1B",
    "item1_answer_prefix": "I1A",
    "item2_l4_heavy": "I2B",
    "item2_l0_l1_hoisted": "I2A",
}
CONVERSATIONS_PATH = Path(__file__).resolve().parent / "conversations.yaml"

TASK_PROMPT = (
    "Answer the customer's after-sales question accurately using the conversation history, "
    "customer profile, pinned facts, and numbered evidence sources. Cite policy claims using "
    "[1], [2]. Preserve all policy windows, amounts, fees, and exclusions. Never invent "
    "order IDs, amounts, dates, or policy rules. Ground every sentence strictly in the "
    "verified order data and numbered sources provided below."
)
TASK_PROMPT_SLIM = (
    "Answer the customer's question using the session context, history, and numbered sources."
)
TOOL_NAMES: tuple[str, ...] = (
    "create_refund_request",
    "get_order",
    "get_tracking",
    "list_recent_orders",
)

# Static session-bound order snapshots matching each conversation in conversations.yaml.
_ORDER_SNAPSHOTS: dict[str, dict[str, Any]] = {
    "conv-01": {
        "order_id": "ORD-000012",
        "order_date": "2026-11-06",
        "status": "shipped",
        "carrier": "Mock Carrier",
        "tracking_number": "MOCK-000012",
        "shipped_date": "2026-11-09",
        "expected_delivery": "2026-11-12",
        "currency": "USD",
        "total": "529.87",
        "coupon_code": "SAVE15",
        "items": [
            {
                "item_id": "ITEM-1201",
                "model": "BHD308/10",
                "name": "Philips Hair Dryer BHD308/10",
                "quantity": 2,
                "unit_price": "87.96",
                "final_sale": False,
                "refunded_quantity": 0,
            },
            {
                "item_id": "ITEM-1202",
                "model": "HD928X",
                "name": "Philips Essential Airfryer HD928X",
                "quantity": 1,
                "unit_price": "353.95",
                "final_sale": False,
                "refunded_quantity": 0,
            },
        ],
    },
    "conv-02": {
        "order_id": "ORD-000019",
        "order_date": "2026-11-14",
        "status": "packed",
        "carrier": "Mock Carrier",
        "tracking_number": "MOCK-000019",
        "shipped_date": None,
        "expected_delivery": "2026-11-20",
        "currency": "USD",
        "total": "318.40",
        "coupon_code": None,
        "items": [
            {
                "item_id": "ITEM-1901",
                "model": "HX6810/50",
                "name": "Philips Sonicare ProtectiveClean HX6810/50",
                "quantity": 1,
                "unit_price": "89.95",
                "final_sale": False,
                "refunded_quantity": 0,
            },
            {
                "item_id": "ITEM-1902",
                "model": "HD9650",
                "name": "Philips Avance Airfryer XXL HD9650",
                "quantity": 1,
                "unit_price": "228.45",
                "final_sale": False,
                "refunded_quantity": 0,
            },
        ],
    },
    "conv-03": {
        "order_id": "ORD-000027",
        "order_date": "2026-11-18",
        "status": "delivered",
        "carrier": "Mock Freight",
        "tracking_number": "MOCK-000027",
        "shipped_date": "2026-11-19",
        "expected_delivery": "2026-11-22",
        "currency": "USD",
        "total": "1149.00",
        "coupon_code": None,
        "items": [
            {
                "item_id": "ITEM-2701",
                "model": "EP3241/54",
                "name": "Philips 3200 Series Espresso EP3241/54",
                "quantity": 1,
                "unit_price": "749.00",
                "final_sale": False,
                "refunded_quantity": 0,
            },
            {
                "item_id": "ITEM-2702",
                "model": "XC8049/01",
                "name": "Philips SpeedPro Max Vacuum XC8049/01",
                "quantity": 1,
                "unit_price": "400.00",
                "final_sale": False,
                "refunded_quantity": 0,
            },
        ],
    },
}


@dataclass(frozen=True)
class KVTurnPrompt:
    strategy: str
    conversation_id: str
    turn_index: int
    messages: list[dict[str, str]]
    prefix_hash: str
    stable_hash: str
    compaction_events: int
    estimated_total_tokens: int
    node: str = "decide"


def _load_conversations(path: Path = CONVERSATIONS_PATH) -> list[dict[str, Any]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Expected list of conversations in {path}")
    return raw


def _build_chunks(items: list[dict[str, Any]]) -> list[RetrievedChunk]:
    chunks: list[RetrievedChunk] = []
    for item in items:
        text = str(item["text"])
        chunks.append(
            RetrievedChunk(
                chunk_id=str(item["chunk_id"]),
                doc_id=str(item["doc_id"]),
                section_id=str(item["section_id"]),
                title=str(item["title"]),
                heading_path=str(item["heading_path"]),
                text=text,
                n_tokens=max(1, len(text) // 4),
                scores={"rerank": float(item.get("score", 0.9))},
            )
        )
    return chunks


def messages_to_openai(messages: list[BaseMessage]) -> list[dict[str, str]]:
    """Convert LangChain messages emitted by ContextBuilder to OpenAI chat message dicts."""
    role_map = {"system": "system", "human": "user", "ai": "assistant"}
    return [
        {"role": role_map.get(msg.type, "user"), "content": str(msg.content)} for msg in messages
    ]


def build_shared_l0_warmup() -> list[dict[str, str]]:
    """Build a minimal prompt whose leading system message matches Atlas's exact L0_global."""
    settings = get_settings().model_copy(deep=True)
    builder = ContextBuilder(settings.context)
    built = builder.build(
        "decide",
        task_prompt=TASK_PROMPT,
        user_text="Warmup.",
        tool_names=TOOL_NAMES,
    )
    return [messages_to_openai(built.messages)[0], {"role": "user", "content": "Warmup."}]


def build_kv_workload(
    strategy: ContextStrategy,
    *,
    conversations: int = 3,
    turns_per_conv: int = 20,
    history_budget: int = 600,
    sliding_window_turns: int = 3,
    chunk_turns: int = 6,
    low_watermark: float = 0.6,
    summary_budget: int = 600,
    run_nonce: str = "kv01",
    fixture_path: Path = CONVERSATIONS_PATH,
) -> list[KVTurnPrompt]:
    """Generate deterministic multi-turn prompt sequences via ContextBuilder + compact_history."""
    settings = get_settings().model_copy(deep=True)
    settings.context.strategy = strategy
    settings.context.sliding_window_turns = sliding_window_turns
    settings.memory.short_term.history_budget = history_budget
    settings.memory.short_term.chunk_turns = chunk_turns
    settings.memory.short_term.low_watermark = low_watermark
    settings.memory.short_term.summary_budget = summary_budget
    settings.memory.short_term.strategy = "rolling" if strategy == "rolling" else "chunked"

    builder = ContextBuilder(settings.context)
    arm_code = _ARM_CODE[strategy]
    specs = _load_conversations(fixture_path)
    selected = specs[: max(1, min(conversations, len(specs)))]
    prompts: list[KVTurnPrompt] = []

    for conv_idx, spec in enumerate(selected, start=1):
        # Fixed-length arm+conv ID in L1_session keeps L0_global authentic while preventing any
        # cross-arm KV cache bleed inside llama.cpp's in-RAM prompt cache.
        customer_profile = (
            f"Customer ID: CUST-{run_nonce}-{arm_code}-{conv_idx:02d}\n"
            f"{str(spec['profile_body']).strip()}"
        )
        evidence = _build_chunks(list(spec.get("evidence") or []))
        pinned_facts = dict(spec.get("pinned_facts") or {})
        all_history: list[BaseMessage] = []
        blocks: list[SummaryBlock] = []
        history_start = 0

        raw_turns = list(spec["turns"])[: max(1, min(turns_per_conv, len(spec["turns"])))]
        for turn_idx, pair in enumerate(raw_turns, start=1):
            user_text = str(pair["user"])
            agent_text = str(pair["assistant"])
            comp_events = 0
            if strategy != "sliding" and all_history:
                comp = compact_history(
                    all_history,
                    active_history_start=history_start,
                    existing_blocks=blocks,
                    current_turn=turn_idx,
                    settings=settings.memory.short_term,
                    models=None,
                    builder=builder,
                )
                blocks = comp.blocks
                history_start = comp.active_history_start
                comp_events = comp.compacted_chunks

            built = builder.build(
                "decide",
                task_prompt=TASK_PROMPT,
                user_text=user_text,
                history=all_history[history_start:],
                customer_profile=customer_profile,
                compacted_blocks=[b.text for b in blocks],
                evidence=evidence,
                pinned_facts=pinned_facts,
                current_date="2026-12-01",
                tool_names=TOOL_NAMES,
            )
            prompts.append(
                KVTurnPrompt(
                    strategy=strategy,
                    conversation_id=str(spec["conv_id"]),
                    turn_index=turn_idx,
                    messages=messages_to_openai(built.messages),
                    prefix_hash=built.prefix_hash,
                    stable_hash=built.stable_hash,
                    compaction_events=comp_events,
                    estimated_total_tokens=built.breakdown.total_tokens,
                    node="decide",
                )
            )
            all_history.append(HumanMessage(content=user_text))
            all_history.append(AIMessage(content=agent_text))

    return prompts


def build_optimization_workload(
    arm: str,
    *,
    conversations: int = 3,
    turns_per_conv: int = 20,
    history_budget: int = 600,
    chunk_turns: int = 6,
    low_watermark: float = 0.6,
    summary_budget: int = 600,
    run_nonce: str = "opt1",
    fixture_path: Path = CONVERSATIONS_PATH,
) -> list[KVTurnPrompt]:
    """Build paired before/after workloads for Item 1 (answer layout) and Item 2 (L0/L1 hoist)."""
    if arm not in OPT_ARMS:
        raise ValueError(f"Unknown optimization arm: {arm}")

    settings = get_settings().model_copy(deep=True)
    settings.context.strategy = "chunked"
    settings.memory.short_term.history_budget = history_budget
    settings.memory.short_term.chunk_turns = chunk_turns
    settings.memory.short_term.low_watermark = low_watermark
    settings.memory.short_term.summary_budget = summary_budget
    settings.memory.short_term.strategy = "chunked"

    if arm == "item1_answer_legacy":
        settings.context.profiles["answer"] = settings.context.profiles["answer"].model_copy(
            update={"legacy_layout": True}
        )
    elif arm == "item1_answer_prefix":
        settings.context.profiles["answer"] = settings.context.profiles["answer"].model_copy(
            update={"legacy_layout": False}
        )

    builder = ContextBuilder(settings.context)
    arm_code = _ARM_CODE[arm]
    rewrite_prompt = (PROMPTS / "rewrite.md").read_text(encoding="utf-8")
    answer_prompt = (PROMPTS / "answer.md").read_text(encoding="utf-8")
    specs = _load_conversations(fixture_path)
    selected = specs[: max(1, min(conversations, len(specs)))]
    prompts: list[KVTurnPrompt] = []

    for conv_idx, spec in enumerate(selected, start=1):
        conv_id = str(spec["conv_id"])
        customer_profile = (
            f"Customer ID: CUST-{run_nonce}-{arm_code}-{conv_idx:02d}\n"
            f"{str(spec['profile_body']).strip()}"
        )
        order_snap = _ORDER_SNAPSHOTS.get(conv_id)
        evidence = _build_chunks(list(spec.get("evidence") or []))
        sources_text = source_blocks(evidence)
        pinned_facts = dict(spec.get("pinned_facts") or {})
        all_history: list[BaseMessage] = []
        blocks: list[SummaryBlock] = []
        history_start = 0

        raw_turns = list(spec["turns"])[: max(1, min(turns_per_conv, len(spec["turns"])))]
        for turn_idx, pair in enumerate(raw_turns, start=1):
            user_text = str(pair["user"])
            agent_text = str(pair["assistant"])
            comp_events = 0
            if all_history:
                comp = compact_history(
                    all_history,
                    active_history_start=history_start,
                    existing_blocks=blocks,
                    current_turn=turn_idx,
                    settings=settings.memory.short_term,
                    models=None,
                    builder=builder,
                )
                blocks = comp.blocks
                history_start = comp.active_history_start
                comp_events = comp.compacted_chunks

            if arm in ("item1_answer_legacy", "item1_answer_prefix"):
                # Real two-node knowledge turn: rewrite -> answer on the same conversation.
                rw = builder.build(
                    "rewrite",
                    task_prompt=rewrite_prompt,
                    user_text=user_text,
                    history=all_history[history_start:],
                    customer_profile=customer_profile,
                    compacted_blocks=[b.text for b in blocks],
                    pinned_facts=pinned_facts,
                )
                prompts.append(
                    KVTurnPrompt(
                        strategy=arm,
                        conversation_id=conv_id,
                        turn_index=turn_idx,
                        messages=messages_to_openai(rw.messages),
                        prefix_hash=rw.prefix_hash,
                        stable_hash=rw.stable_hash,
                        compaction_events=comp_events,
                        estimated_total_tokens=rw.breakdown.total_tokens,
                        node="rewrite",
                    )
                )
                ans = builder.build(
                    "answer",
                    task_prompt=answer_prompt,
                    user_text=f"Question:\n{user_text}\n\nSources:\n{sources_text}",
                    history=all_history[history_start:],
                    customer_profile=customer_profile,
                    compacted_blocks=[b.text for b in blocks],
                    pinned_facts=pinned_facts,
                    current_date="2026-12-01",
                )
                prompts.append(
                    KVTurnPrompt(
                        strategy=arm,
                        conversation_id=conv_id,
                        turn_index=turn_idx,
                        messages=messages_to_openai(ans.messages),
                        prefix_hash=ans.prefix_hash,
                        stable_hash=ans.stable_hash,
                        compaction_events=0,
                        estimated_total_tokens=ans.breakdown.total_tokens,
                        node="answer",
                    )
                )
            else:
                # Item 2: compare static order snapshot + full task rules in L4 vs hoisted L0/L1.
                hoisted = arm == "item2_l0_l1_hoisted"
                built = builder.build(
                    "decide",
                    task_prompt=TASK_PROMPT_SLIM if hoisted else TASK_PROMPT,
                    user_text=user_text,
                    history=all_history[history_start:],
                    customer_profile=customer_profile,
                    session_context=order_snap if hoisted else None,
                    compacted_blocks=[b.text for b in blocks],
                    evidence=evidence,
                    order_context=None if hoisted else order_snap,
                    order_context_never_trim=not hoisted,
                    pinned_facts=pinned_facts,
                    current_date="2026-12-01",
                    tool_names=TOOL_NAMES,
                )
                prompts.append(
                    KVTurnPrompt(
                        strategy=arm,
                        conversation_id=conv_id,
                        turn_index=turn_idx,
                        messages=messages_to_openai(built.messages),
                        prefix_hash=built.prefix_hash,
                        stable_hash=built.stable_hash,
                        compaction_events=comp_events,
                        estimated_total_tokens=built.breakdown.total_tokens,
                        node="decide",
                    )
                )

            all_history.append(HumanMessage(content=user_text))
            all_history.append(AIMessage(content=agent_text))

    return prompts
