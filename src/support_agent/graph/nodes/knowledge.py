"""Retrieve, gate, and answer knowledge questions with source citations."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from support_agent.cache.eligibility import answer_cache_lookup_eligibility
from support_agent.cache.metrics import record_cache_event
from support_agent.context.budget import ContextOverflow
from support_agent.context.builder import BuiltContext
from support_agent.gate.evidence import evaluate
from support_agent.graph.coverage import (
    CoverageAnswer,
    CoverageStatus,
    render_covered_answer,
    render_covered_part,
)
from support_agent.graph.deps import GraphDeps
from support_agent.graph.handoff import (
    PROMPTS,
    HandoffReason,
    make_handoff,
    mark_parts_handed_off,
)
from support_agent.graph.intents import INTENT_TO_PATH, Path
from support_agent.graph.model_data import source_blocks
from support_agent.graph.nodes.answer_budget import Sources, fit_sources
from support_agent.graph.nodes.knowledge_reply import check_citations, multipart_reply, whole_reply
from support_agent.graph.parts import QueryPart
from support_agent.graph.state import ConversationState
from support_agent.grounding.claims import GroundingDraft
from support_agent.memory.long_term.reader import format_turn_memory_messages
from support_agent.reliability.guards import diagnostic_type, is_dependency_failure
from support_agent.reliability.structured import StructuredOutputError
from support_agent.retrieval.filters import knowledge_filters, retrieve_with_filters
from support_agent.retrieval.scope import scope_chunks
from support_agent.retrieval.types import RetrievedChunk

logger = logging.getLogger(__name__)


def _part_sources(part: QueryPart, chunks: list[RetrievedChunk]) -> dict[int, RetrievedChunk]:
    local_ids = {chunk.chunk_id for chunk in part.retrieval}
    return {
        n: chunks[n - 1]
        for n in part.source_numbers
        if 1 <= n <= len(chunks) and chunks[n - 1].chunk_id in local_ids
    }


def _knowledge_part_passed(part: QueryPart) -> bool:
    return (
        part.intent is not None
        and INTENT_TO_PATH[part.intent] == Path.KNOWLEDGE
        and part.gate is not None
        and part.gate.passed
    )


def route_after_gate(state: ConversationState) -> str:
    if state.gate is None:
        raise ValueError("Knowledge path must evaluate the evidence gate before routing")
    return "answer" if state.gate.passed else "handoff"


class KnowledgePath:
    _check_citations = staticmethod(check_citations)

    def __init__(self, deps: GraphDeps) -> None:
        self.deps = deps
        self.prompt = (PROMPTS / "answer.md").read_text(encoding="utf-8")
        self.parts_prompt = (PROMPTS / "answer_parts.md").read_text(encoding="utf-8")

    def retrieve(self, state: ConversationState) -> dict[str, Any]:
        error_type = None
        dependency_unavailable = False
        retrieval = self.deps.settings.retrieval
        filters = None
        filters_applied = False
        scope = retrieval.store_scope
        pool = (
            max(retrieval.rerank_top_k, scope.pool_k) if scope.enabled else retrieval.rerank_top_k
        )
        try:
            filters = knowledge_filters(state.rewritten_query, self.deps.settings)
            eligible, reason = answer_cache_lookup_eligibility(state, self.deps.settings.cache)
            if eligible:
                cached, hit_layer = self.deps.answer_cache().get(
                    query=state.rewritten_query,
                    filters=filters,
                    build_id=self.deps.current_build_id(),
                    prompt_version=self.deps.prompt_version(),
                    models=self.deps.answer_cache_models(),
                )
                if cached is not None and hit_layer is not None:
                    return {
                        "retrieval": cached.retrieval,
                        "retrieval_build_id": cached.retrieval_build_id,
                        "filters": filters,
                        "filters_applied": cached.filters_applied,
                        "retrieval_error_type": None,
                        "retrieval_dependency_unavailable": False,
                        "gate": cached.gate,
                        "coverage": cached.coverage,
                        "claims": cached.claims,
                        "claims_removed": cached.claims_removed,
                        "answer": cached.answer,
                        "citations": [c.model_dump() for c in cached.citations],
                        "answer_status": "answered",
                        "answer_cache_hit": hit_layer,
                        "answered_by_model": dict(cached.models),
                        "trace": [*state.trace, "retrieve"],
                    }
            elif self.deps.settings.cache.enabled and self.deps.settings.cache.answer.enabled:
                record_cache_event("answer", "bypass", observer=self.deps.observer, reason=reason)
            ranked, filters_applied = retrieve_with_filters(
                self.deps.knowledge_retriever(), state.rewritten_query, pool, filters
            )
            chunks, store, dropped = scope_chunks(
                state.rewritten_query, ranked, scope, retrieval.rerank_top_k
            )
            if dropped:
                logger.info("Store scope %s dropped %d other-store chunks", store, dropped)
        except Exception as error:
            error_type = diagnostic_type(error)
            dependency_unavailable = is_dependency_failure(error)
            logger.warning("Knowledge retrieval failed: %s", error_type)
            chunks = []
        return {
            "retrieval": chunks,
            "retrieval_build_id": self.deps.current_build_id(),
            "filters": filters,
            "filters_applied": filters_applied,
            "retrieval_error_type": error_type,
            "retrieval_dependency_unavailable": dependency_unavailable,
            "trace": [*state.trace, "retrieve"],
        }

    def gate(self, state: ConversationState) -> dict[str, Any]:
        result = evaluate(
            state.rewritten_query,
            state.retrieval,
            self.deps.settings.gate,
            allow_untuned=self.deps.allow_untuned_gate,
        )
        return {"gate": result, "trace": [*state.trace, "gate"]}

    def handoff(self, state: ConversationState) -> dict[str, Any]:
        current = state.model_copy(deep=True)
        current.trace.append("handoff")
        reason = (
            HandoffReason.DEPENDENCY_UNAVAILABLE
            if state.retrieval_dependency_unavailable
            else HandoffReason.RETRIEVAL_ERROR
            if state.retrieval_error_type
            else HandoffReason.LOW_EVIDENCE
        )
        if state.route_source == "parts":
            current.parts = mark_parts_handed_off(state.parts, reason)
            return {**make_handoff(current, reason), "trace": current.trace, "parts": current.parts}
        return {**make_handoff(current, reason), "trace": current.trace}

    def answer(self, state: ConversationState) -> dict[str, Any]:
        if state.gate is None or not state.gate.passed:
            return self.handoff(state)
        if state.route_source == "parts":
            return self._answer_parts(state)
        top = state.retrieval[: self.deps.settings.retrieval.rerank_top_k]

        def whole_data(kept: Sources) -> str:
            sources = source_blocks(list(kept[0].values()))
            return f"Question:\n{state.rewritten_query}\n\nSources:\n{sources}"

        fitted = self._fit(state, self.prompt, {0: dict(enumerate(top, start=1))}, whole_data)
        chunks = list(fitted[0][0].values()) if fitted else []
        coverage = self._request_coverage(state, fitted[1] if fitted else None)
        if isinstance(coverage, dict):
            return coverage
        status, text = render_covered_answer(coverage, chunks)
        if status != "answered":
            current = state.model_copy(update={"coverage": coverage})
            return {**self._answer_handoff(current, status), "coverage": coverage}
        current = state.model_copy(update={"coverage": coverage})
        trace = [*state.trace, "answer"]
        if not self.deps.settings.grounding.enabled:
            return whole_reply(current, [text], trace)
        return {
            "coverage": coverage,
            "grounding_drafts": [
                GroundingDraft(
                    part=index,
                    question=decision.question,
                    text=decision.answer,
                    source_numbers=sorted({quote.source for quote in decision.evidence}),
                )
                for index, decision in enumerate(coverage.parts)
            ],
            "trace": trace,
        }

    def _answer_parts(self, state: ConversationState) -> dict[str, Any]:
        candidates = {
            index: _part_sources(part, state.retrieval)
            for index, part in enumerate(state.parts)
            if _knowledge_part_passed(part)
        }
        if (
            state.retrieval_error_type
            or state.retrieval_dependency_unavailable
            or not candidates
            or (
                not self.deps.settings.knowledge.partial_answers
                and len(candidates) != len(state.parts)
            )
        ):
            return self.handoff(state)

        # The model sees no question or source belonging only to a failed part.
        def parts_data(kept: Sources) -> str:
            data = [
                {
                    "question": state.parts[index].text,
                    "sources": [
                        {"number": n, "heading": chunk.heading_path, "text": chunk.text}
                        for n, chunk in sources.items()
                    ],
                }
                for index, sources in kept.items()
            ]
            return json.dumps(data, ensure_ascii=False)

        fitted = self._fit(state, self.parts_prompt, candidates, parts_data)
        if fitted is not None:
            candidates = fitted[0]
        coverage = self._request_coverage(state, fitted[1] if fitted else None)
        if isinstance(coverage, dict):
            return coverage
        current = state.model_copy(update={"coverage": coverage})
        if [part.question for part in coverage.parts] != [
            state.parts[index].text.strip() for index in candidates
        ]:
            return self._answer_handoff(current, "invalid_output")
        return self._render_parts(current, candidates, coverage)

    def _render_parts(
        self,
        state: ConversationState,
        sources: dict[int, dict[int, RetrievedChunk]],
        coverage: CoverageAnswer,
    ) -> dict[str, Any]:
        parts = list(state.parts)
        paragraphs: list[str] = []
        drafts: list[GroundingDraft] = []
        failures: list[CoverageStatus] = []
        for (index, assigned), decision in zip(sources.items(), coverage.parts, strict=True):
            status, text, numbers = render_covered_part(decision, assigned)
            if status != "answered":
                failures.append(status)
                parts[index] = parts[index].model_copy(update={"failure_reason": status})
                continue
            paragraphs.append(text)
            if self.deps.settings.grounding.enabled:
                drafts.append(
                    GroundingDraft(
                        part=index,
                        question=parts[index].text,
                        text=decision.answer,
                        source_numbers=numbers,
                    )
                )
            parts[index] = parts[index].model_copy(
                update={
                    "answered": True,
                    "cited_section_ids": list(
                        dict.fromkeys(assigned[number].section_id for number in numbers)
                    ),
                }
            )

        current = state.model_copy(update={"parts": parts})
        if failures and (not paragraphs or not self.deps.settings.knowledge.partial_answers):
            return self._answer_handoff(current, failures[0])

        trace = [*state.trace, "answer"]
        if self.deps.settings.grounding.enabled:
            return {
                "grounding_drafts": drafts,
                "coverage": coverage,
                "parts": parts,
                "trace": trace,
            }
        return multipart_reply(current, paragraphs, trace)

    def _build(self, state: ConversationState, prompt: str, data: str) -> BuiltContext | None:
        """The answer context, or None when it exceeds the answer token budget."""
        try:
            built = self.deps.context_builder().build(
                "answer",
                task_prompt=prompt,
                user_text=data,
                history=state.messages[state.history_start_index : -1],
                customer_profile=state.customer_profile,
                session_context=state.session_context,
                compacted_blocks=[b.text for b in state.compacted_blocks],
                pinned_facts=(
                    state.pinned_facts.render_dict() or None
                    if self.deps.settings.memory.short_term.enabled
                    else None
                ),
                current_date=self.deps.settings.orders.today,
                extra_l4_messages=format_turn_memory_messages(state.turn_memory_hints),
            )
        except ContextOverflow:
            return None
        if (
            not self.deps.settings.context.enabled
            or not self.deps.settings.knowledge.fit_answer_budget
        ):
            # The context switch restores the pre-builder call exactly, which had no budget;
            # the knowledge switch keeps the old over-budget call so the fix can be measured.
            return built
        # The answer profile's legacy layout does not enforce the budget itself.
        breakdown = built.breakdown
        return built if breakdown.total_tokens <= breakdown.budget_tokens else None

    def _fit(
        self,
        state: ConversationState,
        prompt: str,
        candidates: Sources,
        render: Callable[[Sources], str],
    ) -> tuple[Sources, BuiltContext] | None:
        fitted = fit_sources(candidates, lambda kept: self._build(state, prompt, render(kept)))
        if fitted is None:
            return None
        kept, built, dropped = fitted
        if dropped:
            logger.info("Answer sources trimmed to the token budget: %d dropped", dropped)
        return kept, built

    def _request_coverage(
        self, state: ConversationState, built: BuiltContext | None
    ) -> CoverageAnswer | dict[str, Any]:
        try:
            if built is None:
                profile = self.deps.settings.context.profile_for("answer")
                raise ContextOverflow("answer", profile.total_tokens + 1, profile.total_tokens)
            response, _ = self.deps.models.structured(
                "answer",
                "main",
                CoverageAnswer,
                built,
            )
        except ContextOverflow:
            cb = getattr(self.deps.observer, "context_overflow", None)
            if callable(cb):
                cb("answer")
            current = state.model_copy(deep=True)
            current.trace.append("handoff")
            return {
                **make_handoff(current, HandoffReason.CONTEXT_OVERFLOW),
                "trace": current.trace,
                "citations": [],
                "answer_status": "model_error",
                "answer_error_type": "ContextOverflow",
            }
        except StructuredOutputError as error:
            return {
                **self._answer_handoff(state, "invalid_output"),
                "answer_error_type": error.error_type,
            }
        except Exception as error:
            logger.warning("Knowledge answer failed: %s", type(error).__name__)
            return {
                **self._answer_handoff(
                    state, "model_error", dependency_unavailable=is_dependency_failure(error)
                ),
                "answer_error_type": type(error).__name__,
            }
        return response.value

    def _answer_handoff(
        self, state: ConversationState, status: str, *, dependency_unavailable: bool = False
    ) -> dict[str, Any]:
        current = state.model_copy(deep=True)
        current.trace.append("handoff")
        reason = (
            HandoffReason.DEPENDENCY_UNAVAILABLE
            if dependency_unavailable
            else HandoffReason.ANSWER_ERROR
            if status == "model_error"
            else HandoffReason.INCOMPLETE_EVIDENCE
            if status in {"insufficient_coverage", "implied_by_absence"}
            else HandoffReason.INVALID_ANSWER
        )
        parts_update: dict[str, Any] = {}
        if state.route_source == "parts":
            current.parts = mark_parts_handed_off(state.parts, status)
            parts_update["parts"] = current.parts
            parts_update["coverage"] = current.coverage
        return {
            **make_handoff(current, reason),
            **parts_update,
            "trace": current.trace,
            "citations": [],
            "answer_status": status,
        }
