"""Between-turn async compaction with lock-free LLM calls and optimistic CAS commits."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal, get_args

from anyio import to_thread
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ConfigDict

from support_agent.memory.settings import ShortTermMemorySettings
from support_agent.memory.short_term.compaction import (
    SummaryBlock,
    compact_history,
    needs_compaction,
)

if TYPE_CHECKING:
    from support_agent.api.locks import ConversationLocks
    from support_agent.api.runner import Graph
    from support_agent.config import Settings
    from support_agent.context.builder import ContextBuilder
    from support_agent.reliability.llm_calls import ReliableModels

logger = logging.getLogger(__name__)

AsyncCompactionOutcome = Literal[
    "committed",
    "noop",
    "skipped_below_budget",
    "skipped_disabled",
    "skipped_lock_busy",
    "skipped_lock_unavailable",
    "skipped_capacity",
    "deduped",
    "aborted_cas_conflict",
    "aborted_state_changed",
    "aborted_shutdown",
    "error",
]
ASYNC_COMPACTION_OUTCOMES: frozenset[str] = frozenset(get_args(AsyncCompactionOutcome))


class AsyncCompactionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    thread_id: str
    outcome: AsyncCompactionOutcome
    compacted_chunks: int = 0
    second_level_merges: int = 0
    summariser_calls: int = 0
    active_history_start: int | None = None
    block_count: int | None = None


def _message_identity(msg: BaseMessage) -> tuple[str, Any, str | None]:
    return (msg.type, msg.content, getattr(msg, "id", None))


def _messages_match(expected: Sequence[BaseMessage], actual: Sequence[BaseMessage]) -> bool:
    if len(expected) != len(actual):
        return False
    return all(
        _message_identity(a) == _message_identity(b) for a, b in zip(expected, actual, strict=True)
    )


def _parse_blocks(raw: Any) -> list[SummaryBlock]:
    if not isinstance(raw, list):
        return []
    return [
        item if isinstance(item, SummaryBlock) else SummaryBlock.model_validate(item)
        for item in raw
    ]


class AsyncCompactionCoordinator:
    """Runs chunked compaction between user turns without blocking live requests.

    Protocol per scheduled thread:
    1. Snapshot checkpoint state and check whether active history exceeds budget.
    2. Invoke the summariser LLM *without* holding the conversation lock.
    3. Try a non-blocking acquire on ``ConversationLocks``. If busy, skip without
       blocking the active user turn.
    4. Re-read checkpoint state and verify optimistic CAS invariants
       (``history_start_index``, existing block IDs, no pending interrupt / human_mode,
       and identical message prefix over the compacted slice) before calling
       ``graph.update_state``.
    """

    def __init__(
        self,
        *,
        graph: Graph,
        locks: ConversationLocks,
        settings: Settings,
        models: ReliableModels,
        builder: ContextBuilder,
        observer: Callable[[AsyncCompactionOutcome], None] | None = None,
    ) -> None:
        self.graph = graph
        self.locks = locks
        self.settings = settings
        self.models = models
        self.builder = builder
        self.observer = observer
        self._state_lock = Lock()
        self._in_flight_threads: set[str] = set()
        self._active_count = 0
        self._closed = False
        self._tasks: set[asyncio.Task[AsyncCompactionReport]] = set()
        self._outcome_counts: dict[AsyncCompactionOutcome, int] = {}

    @property
    def enabled(self) -> bool:
        st = self.settings.memory.short_term
        return (
            st.enabled
            and st.compaction_enabled
            and st.async_compaction
            and self.settings.context.strategy != "sliding"
        )

    def outcome_counts(self) -> dict[AsyncCompactionOutcome, int]:
        with self._state_lock:
            return dict(self._outcome_counts)

    def in_flight_threads(self) -> frozenset[str]:
        with self._state_lock:
            return frozenset(self._in_flight_threads)

    def _record(self, outcome: AsyncCompactionOutcome) -> None:
        with self._state_lock:
            self._outcome_counts[outcome] = self._outcome_counts.get(outcome, 0) + 1
        if self.observer is not None:
            try:
                self.observer(outcome)
            except Exception:
                logger.debug("Async compaction observer failed", exc_info=True)

    def _is_closed(self) -> bool:
        with self._state_lock:
            return self._closed

    def _effective_settings(self) -> ShortTermMemorySettings:
        st = self.settings.memory.short_term
        strategy: Literal["chunked", "rolling"] = (
            "rolling" if self.settings.context.strategy == "rolling" else "chunked"
        )
        return st.model_copy(update={"strategy": strategy})

    def schedule(self, thread_id: str) -> asyncio.Task[AsyncCompactionReport] | None:
        """Schedule background compaction for ``thread_id`` if enabled and capacity allows."""
        if not self.enabled:
            self._record("skipped_disabled")
            return None

        max_in_flight = self.settings.memory.short_term.async_compaction_max_in_flight
        with self._state_lock:
            if self._closed:
                outcome: AsyncCompactionOutcome | None = "aborted_shutdown"
            elif thread_id in self._in_flight_threads:
                outcome = "deduped"
            elif self._active_count >= max_in_flight:
                outcome = "skipped_capacity"
            else:
                self._in_flight_threads.add(thread_id)
                self._active_count += 1
                outcome = None

        if outcome is not None:
            self._record(outcome)
            return None

        try:
            task: asyncio.Task[AsyncCompactionReport] = asyncio.create_task(
                self._run_scheduled(thread_id),
                name=f"atlas-async-compact:{thread_id}",
            )
        except Exception:
            self._release_slot(thread_id)
            self._record("error")
            raise

        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _release_slot(self, thread_id: str) -> None:
        with self._state_lock:
            self._in_flight_threads.discard(thread_id)
            self._active_count = max(0, self._active_count - 1)

    async def _run_scheduled(self, thread_id: str) -> AsyncCompactionReport:
        try:
            return await to_thread.run_sync(self.compact_once, thread_id)
        finally:
            self._release_slot(thread_id)

    def compact_once(self, thread_id: str) -> AsyncCompactionReport:
        """Run one lock-free snapshot/summarise + short-lock CAS commit cycle."""
        from support_agent.api.locks import LockUnavailable

        if not self.enabled:
            return self._finish(
                AsyncCompactionReport(thread_id=thread_id, outcome="skipped_disabled")
            )
        if self._is_closed():
            return self._finish(
                AsyncCompactionReport(thread_id=thread_id, outcome="aborted_shutdown")
            )

        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        effective_st = self._effective_settings()

        try:
            snapshot = self.graph.get_state(config)
            values = snapshot.values or {}
            if snapshot.interrupts or values.get("human_mode"):
                return self._finish(
                    AsyncCompactionReport(thread_id=thread_id, outcome="aborted_state_changed")
                )

            snapshot_messages = list(values.get("messages", []))
            expected_start = int(values.get("history_start_index", 0))
            existing_blocks = _parse_blocks(values.get("compacted_blocks", []))
            expected_block_ids = tuple(b.block_id for b in existing_blocks)

            if not needs_compaction(
                snapshot_messages,
                active_history_start=expected_start,
                settings=effective_st,
                counter=self.builder.counter,
            ):
                return self._finish(
                    AsyncCompactionReport(
                        thread_id=thread_id,
                        outcome="skipped_below_budget",
                        active_history_start=expected_start,
                        block_count=len(existing_blocks),
                    )
                )

            current_turn = max(
                1, sum(1 for msg in snapshot_messages if isinstance(msg, HumanMessage))
            )

            # Phase 2: Lock-free summarisation so live user turns are never blocked with 409.
            comp = compact_history(
                snapshot_messages,
                active_history_start=expected_start,
                existing_blocks=existing_blocks,
                current_turn=current_turn,
                settings=effective_st,
                models=self.models,
                builder=self.builder,
            )
            if comp.compacted_chunks == 0 and comp.second_level_merges == 0:
                return self._finish(
                    AsyncCompactionReport(
                        thread_id=thread_id,
                        outcome="noop",
                        summariser_calls=comp.summariser_calls,
                        active_history_start=expected_start,
                        block_count=len(existing_blocks),
                    )
                )

            if self._is_closed():
                return self._finish(
                    AsyncCompactionReport(
                        thread_id=thread_id,
                        outcome="aborted_shutdown",
                        summariser_calls=comp.summariser_calls,
                    )
                )

            # Phase 3: Non-blocking lock acquire + optimistic CAS verification + state update.
            try:
                token = self.locks.acquire(thread_id)
            except LockUnavailable:
                return self._finish(
                    AsyncCompactionReport(
                        thread_id=thread_id,
                        outcome="skipped_lock_unavailable",
                        summariser_calls=comp.summariser_calls,
                    )
                )
            if token is None:
                return self._finish(
                    AsyncCompactionReport(
                        thread_id=thread_id,
                        outcome="skipped_lock_busy",
                        summariser_calls=comp.summariser_calls,
                    )
                )

            try:
                if self._is_closed():
                    return self._finish(
                        AsyncCompactionReport(
                            thread_id=thread_id,
                            outcome="aborted_shutdown",
                            summariser_calls=comp.summariser_calls,
                        )
                    )
                latest = self.graph.get_state(config)
                latest_values = latest.values or {}
                if latest.interrupts or latest_values.get("human_mode"):
                    return self._finish(
                        AsyncCompactionReport(
                            thread_id=thread_id,
                            outcome="aborted_state_changed",
                            summariser_calls=comp.summariser_calls,
                        )
                    )

                latest_start = int(latest_values.get("history_start_index", 0))
                latest_blocks = _parse_blocks(latest_values.get("compacted_blocks", []))
                latest_block_ids = tuple(b.block_id for b in latest_blocks)
                latest_messages = list(latest_values.get("messages", []))

                cas_ok = (
                    latest_start == expected_start
                    and latest_block_ids == expected_block_ids
                    and len(latest_messages) >= comp.active_history_start
                    and _messages_match(
                        snapshot_messages[expected_start : comp.active_history_start],
                        latest_messages[expected_start : comp.active_history_start],
                    )
                )
                if not cas_ok:
                    logger.info(
                        "Aborting async compaction commit for %s due to CAS conflict", thread_id
                    )
                    return self._finish(
                        AsyncCompactionReport(
                            thread_id=thread_id,
                            outcome="aborted_cas_conflict",
                            summariser_calls=comp.summariser_calls,
                            active_history_start=latest_start,
                            block_count=len(latest_blocks),
                        )
                    )

                self.graph.update_state(
                    config,
                    {
                        "compacted_blocks": comp.blocks,
                        "history_start_index": comp.active_history_start,
                    },
                )
                return self._finish(
                    AsyncCompactionReport(
                        thread_id=thread_id,
                        outcome="committed",
                        compacted_chunks=comp.compacted_chunks,
                        second_level_merges=comp.second_level_merges,
                        summariser_calls=comp.summariser_calls,
                        active_history_start=comp.active_history_start,
                        block_count=len(comp.blocks),
                    )
                )
            finally:
                self.locks.release(thread_id, token)
        except Exception as error:
            logger.warning("Async compaction failed for %s: %s", thread_id, type(error).__name__)
            return self._finish(AsyncCompactionReport(thread_id=thread_id, outcome="error"))

    def _finish(self, report: AsyncCompactionReport) -> AsyncCompactionReport:
        self._record(report.outcome)
        return report

    async def drain(self, timeout_s: float = 5.0) -> None:
        """Wait for currently scheduled background compaction tasks to finish."""
        pending = list(self._tasks)
        if not pending:
            return
        done, still_pending = await asyncio.wait(pending, timeout=timeout_s)
        for task in done:
            # Consume exceptions so asyncio never logs "Task exception was never retrieved".
            if not task.cancelled():
                task.exception()
        if still_pending:
            logger.warning(
                "Async compaction drain timed out with %d task(s) still running",
                len(still_pending),
            )

    async def close(self, timeout_s: float = 5.0) -> None:
        """Stop scheduling new compactions and drain/cancel running tasks before shutdown."""
        with self._state_lock:
            self._closed = True
        pending = list(self._tasks)
        if not pending:
            return
        done, still_pending = await asyncio.wait(pending, timeout=timeout_s)
        for task in done:
            if not task.cancelled():
                task.exception()
        for task in still_pending:
            task.cancel()
        if still_pending:
            await asyncio.gather(*still_pending, return_exceptions=True)
