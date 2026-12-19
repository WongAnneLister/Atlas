"""Validated conversation state shared by the fixed workflow nodes."""

from operator import add
from typing import Annotated, Any, Literal

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field

from support_agent.cache.metrics import CacheEvent, CacheLayer
from support_agent.context.builder import ContextCallRecord
from support_agent.gate.evidence import GateResult
from support_agent.graph.coverage import CoverageAnswer
from support_agent.graph.handoff import HandoffPayload
from support_agent.graph.intents import Intent, Path
from support_agent.graph.parts import PartRetrievalResult, QueryPart
from support_agent.grounding.claims import ClaimAssessment, GroundingDraft
from support_agent.guardrails.input import InputAction
from support_agent.memory.short_term.compaction import SummaryBlock
from support_agent.memory.short_term.facts import PinnedFacts
from support_agent.reliability.events import ReliabilityEvent
from support_agent.retrieval.filters import RetrievalFilters
from support_agent.retrieval.types import RetrievedChunk


class CitationRecord(BaseModel):
    n: int = Field(gt=0)
    chunk_id: str
    section_id: str
    heading_path: str


class PartReply(BaseModel):
    """The knowledge parts' reply, kept while the operational part of the same message runs."""

    answer: str = ""
    citations: list[CitationRecord] = Field(default_factory=list)
    handoff: HandoffPayload | None = None
    parts: list[QueryPart] = Field(default_factory=list)
    # The kept chunks, so the output guard's evidence still covers the knowledge citations.
    retrieval: list[RetrievedChunk] = Field(default_factory=list)


class ConversationState(BaseModel):
    messages: Annotated[list[AnyMessage], add_messages] = Field(default_factory=list)
    customer_id: str | None = None
    rewritten_query: str = ""
    input_guard_action: InputAction = "allow"
    guardrail_flags: list[str] = Field(default_factory=list)
    output_guard_flag: str | None = None
    intent: Intent | None = None
    intent_confidence: float = Field(default=0, ge=0, le=1, allow_inf_nan=False)
    path: Path | None = None
    route_source: Literal["whole", "parts"] = "whole"
    parts: list[QueryPart] = Field(default_factory=list)
    operational_part: QueryPart | None = None
    # A policy question about the customer's own order: checked against that order, decide-only.
    own_order: bool = False
    part_reply: PartReply | None = None
    part_retrievals: Annotated[list[PartRetrievalResult], add] = Field(default_factory=list)
    intent_low_confidence: bool = False
    classification_failed: bool = False
    classification_error_type: str | None = None
    classifier_model: str | None = None
    answered_by_model: dict[str, str] = Field(default_factory=dict)
    reliability_events: list[ReliabilityEvent] = Field(default_factory=list)
    cache_events: list[CacheEvent] = Field(default_factory=list)
    context_calls: list[ContextCallRecord] = Field(default_factory=list)
    answer_cache_hit: CacheLayer | None = None
    retrieval_build_id: str | None = None
    retrieval: list[RetrievedChunk] = Field(default_factory=list)
    filters: RetrievalFilters | None = None
    filters_applied: bool = False
    gate: GateResult | None = None
    retrieval_error_type: str | None = None
    retrieval_dependency_unavailable: bool = False
    answer_status: Literal[
        "not_attempted",
        "answered",
        "partial",
        "model_error",
        "invalid_output",
        "invalid_citation",
        "insufficient_coverage",
        "implied_by_absence",
        "invalid_evidence",
        "guardrail_blocked",
        "low_grounding",
    ] = "not_attempted"
    answer_error_type: str | None = None
    coverage: CoverageAnswer | None = None
    grounding_drafts: list[GroundingDraft] = Field(default_factory=list)
    claims: list[ClaimAssessment] | None = None
    claims_removed: int = Field(default=0, ge=0)
    order_context: dict[str, Any] | None = None
    refund_candidates: list[dict[str, Any]] = Field(default_factory=list)
    refund_order_id: str | None = None
    # 41: the product the customer named, as {"product", "category"}; category None when the
    # store does not sell it. And the picked order the customer kept after the status card.
    refund_product: dict[str, Any] | None = None
    refund_status_confirmed: str | None = None
    refund_policy_query: str = ""
    refund_decision: dict[str, Any] | None = None
    refund_request: dict[str, Any] | None = None
    # The customer's answer to the refund confirmation card; None when no card was shown.
    refund_confirmed: bool | None = None
    handoff: HandoffPayload | None = None
    tool_errors: int = Field(default=0, ge=0)
    consecutive_tool_errors: int = Field(default=0, ge=0)
    agent_steps: int = Field(default=0, ge=0)
    # Set by the order loop when no tool was called; routes to retrieval.
    fallback_to_knowledge: bool = False
    answer: str = ""
    citations: list[CitationRecord] = Field(default_factory=list)
    trace: list[str] = Field(default_factory=list)
    # Short-term memory layers persisted across turns via the checkpointer.
    pinned_facts: PinnedFacts = Field(default_factory=PinnedFacts)
    compacted_blocks: list[SummaryBlock] = Field(default_factory=list)
    history_start_index: int = Field(default=0, ge=0)
    compaction_events: int = Field(default=0, ge=0)
    second_level_compactions: int = Field(default=0, ge=0)
    summariser_calls: int = Field(default=0, ge=0)
    # Long-term memory: L1_session is frozen at turn 1; turn_memory_hints is per-turn (L4).
    customer_profile: str | None = None
    session_context: dict[str, Any] | None = None
    customer_profile_loaded: bool = False
    loaded_memory_ids: list[str] = Field(default_factory=list)
    turn_memory_hints: list[str] = Field(default_factory=list)
    # Human handoff takeover mode (Commit 31): checkpointed across turns until resolved.
    human_mode: bool = False
    active_handoff_id: str | None = None
    # Per turn: the handoff or the customer's message did not reach the human queue.
    handoff_delivery_failed: bool = False
