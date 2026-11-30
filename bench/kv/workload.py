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
from support_agent.memory.short_term.compaction import SummaryBlock, compact_history
from support_agent.retrieval.types import RetrievedChunk

STRATEGIES: tuple[ContextStrategy, ...] = ("sliding", "rolling", "chunked", "chunked_nocache")
_ARM_CODE: dict[ContextStrategy, str] = {
    "sliding": "SLD",
    "rolling": "ROL",
    "chunked": "CHK",
    "chunked_nocache": "NOC",
}
CONVERSATIONS_PATH = Path(__file__).resolve().parent / "conversations.yaml"

TASK_PROMPT = (
    "Answer the customer's after-sales question accurately using the conversation history, "
    "customer profile, pinned facts, and numbered evidence sources. Cite policy claims using "
    "[1], [2]. Never invent order IDs, amounts, dates, or policy rules."
)
TOOL_NAMES: tuple[str, ...] = (
    "create_refund_request",
    "get_order",
    "get_tracking",
    "list_recent_orders",
)


@dataclass(frozen=True)
class KVTurnPrompt:
    strategy: ContextStrategy
    conversation_id: str
    turn_index: int
    messages: list[dict[str, str]]
    prefix_hash: str
    stable_hash: str
    compaction_events: int
    estimated_total_tokens: int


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
                )
            )
            all_history.append(HumanMessage(content=user_text))
            all_history.append(AIMessage(content=agent_text))

    return prompts
