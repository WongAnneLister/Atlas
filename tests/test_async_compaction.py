"""Offline unit, concurrency, and race-condition tests for async between-turn compaction."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from typing import Any

import httpx
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from prometheus_client import CollectorRegistry

from support_agent.api.app import create_app
from support_agent.api.deps import ApiDeps
from support_agent.api.locks import ConversationLocks
from support_agent.config import Settings, get_settings
from support_agent.graph.deps import GraphDeps
from support_agent.graph.intents import Intent
from support_agent.graph.nodes.rewrite import make_rewrite_node
from support_agent.graph.state import ConversationState
from support_agent.infra.redis import NullRedis
from support_agent.memory.short_term.async_compaction import (
    AsyncCompactionCoordinator,
    AsyncCompactionOutcome,
)
from support_agent.memory.short_term.compaction import SummaryBlock
from test_api import REQUEST, events, session_header
from test_graph_knowledge import CoverageFake, FixedRetriever, evidence, part
from test_refund_flow import fast


class BlockingSummariser(FakeListChatModel):
    """Fake model that pauses on summariser calls so race tests can interleave deterministically."""

    entered: Any = None
    release: Any = None
    calls: int = 0
    summary_reply: str = "- Customer asked about shipping and return policy details."

    def invoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        if self.entered is not None:
            self.entered.set()
        if self.release is not None:
            assert self.release.wait(5), "Test forgot to release BlockingSummariser"
        return AIMessage(content=self.summary_reply)


class MixedFastModel(FakeListChatModel):
    """Fast model serving classify (structured), rewrite, and gated async summarise calls."""

    entered: Any = None
    release: Any = None
    summarise_calls: int = 0

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        return fast(Intent.CHITCHAT_OTHER).with_structured_output(schema, **kwargs)

    def invoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:
        text = ""
        if isinstance(input, list) and input:
            last = input[-1]
            text = last.content if isinstance(getattr(last, "content", None), str) else ""
        if "Conversation chunk to summarise:" in text:
            self.summarise_calls += 1
            if self.entered is not None:
                self.entered.set()
            if self.release is not None:
                assert self.release.wait(5), "Test forgot to release MixedFastModel"
            return AIMessage(content="- Customer discussed policy details.")
        return AIMessage(content="What is the return window?")


@dataclass
class FakeSnapshot:
    values: dict[str, Any]
    interrupts: tuple[Any, ...] = ()


@dataclass
class ThreadSafeFakeGraph:
    """Minimal thread-safe checkpoint graph stub for deterministic race-condition tests."""

    states: dict[str, FakeSnapshot] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    update_calls: int = 0

    def get_state(self, config: dict[str, Any]) -> FakeSnapshot:
        tid = config["configurable"]["thread_id"]
        with self._lock:
            snap = self.states[tid]
            return FakeSnapshot(
                values={
                    **snap.values,
                    "messages": list(snap.values.get("messages", [])),
                    "compacted_blocks": list(snap.values.get("compacted_blocks", [])),
                },
                interrupts=tuple(snap.interrupts),
            )

    def update_state(self, config: dict[str, Any], values: dict[str, Any]) -> None:
        tid = config["configurable"]["thread_id"]
        with self._lock:
            snap = self.states[tid]
            merged = dict(snap.values)
            if "messages" in values:
                merged["messages"] = [*merged.get("messages", []), *values["messages"]]
            for k, v in values.items():
                if k != "messages":
                    merged[k] = v
            self.states[tid] = FakeSnapshot(values=merged, interrupts=snap.interrupts)
            self.update_calls += 1

    def set_interrupt(self, thread_id: str, interrupts: tuple[Any, ...]) -> None:
        with self._lock:
            snap = self.states[thread_id]
            self.states[thread_id] = FakeSnapshot(values=snap.values, interrupts=interrupts)


def _long_history(turns: int = 8) -> list[BaseMessage]:
    msgs: list[BaseMessage] = []
    for t in range(1, turns + 1):
        msgs.append(
            HumanMessage(
                id=f"h-{t}",
                content=f"Turn {t}: asking about return shipping policy " + "detail " * 25,
            )
        )
        msgs.append(
            AIMessage(
                id=f"a-{t}",
                content=f"Turn {t}: return window policy response " + "info " * 25,
            )
        )
    return msgs


def _async_settings(
    *,
    history_budget: int = 250,
    chunk_turns: int = 3,
    low_watermark: float = 0.5,
    max_in_flight: int = 4,
    fallback_mult: float = 1.5,
) -> Settings:
    settings = get_settings().model_copy(deep=True)
    settings.graph.checkpoint_backend = "memory"
    st = settings.memory.short_term
    st.enabled = True
    st.compaction_enabled = True
    st.async_compaction = True
    st.history_budget = history_budget
    st.chunk_turns = chunk_turns
    st.low_watermark = low_watermark
    st.async_compaction_max_in_flight = max_in_flight
    st.async_compaction_inline_fallback_multiplier = fallback_mult
    return settings


async def test_async_compaction_commits_between_turns_without_blocking_live_user() -> None:
    entered = threading.Event()
    release = threading.Event()
    model = BlockingSummariser(responses=["unused"], entered=entered, release=release)
    settings = _async_settings()
    graph = ThreadSafeFakeGraph(
        states={
            "c1:t1": FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                }
            )
        }
    )
    locks = ConversationLocks(NullRedis(), ttl_s=30)
    seen_outcomes: list[AsyncCompactionOutcome] = []

    with GraphDeps(settings=settings, fast_model=model) as deps:
        coord = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
            observer=seen_outcomes.append,
        )
        task = coord.schedule("c1:t1")
        assert task is not None
        assert await asyncio.to_thread(entered.wait, 2)

        # Lock-free LLM execution: a live user turn acquires the conversation lock immediately!
        live_token = locks.acquire("c1:t1")
        assert live_token is not None
        locks.release("c1:t1", live_token)

        release.set()
        report = await task

    assert report.outcome == "committed"
    assert report.compacted_chunks >= 1
    assert report.summariser_calls >= 1
    assert seen_outcomes == ["committed"]
    latest = graph.get_state({"configurable": {"thread_id": "c1:t1"}})
    assert len(latest.values["compacted_blocks"]) == report.block_count
    assert latest.values["history_start_index"] == report.active_history_start
    assert latest.values["history_start_index"] > 0


async def test_race_user_turn_active_during_commit_skips_cleanly_without_blocking() -> None:
    entered = threading.Event()
    release = threading.Event()
    model = BlockingSummariser(responses=["unused"], entered=entered, release=release)
    settings = _async_settings()
    graph = ThreadSafeFakeGraph(
        states={
            "c1:t1": FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                }
            )
        }
    )
    locks = ConversationLocks(NullRedis(), ttl_s=30)

    with GraphDeps(settings=settings, fast_model=model) as deps:
        coord = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
        )
        task = coord.schedule("c1:t1")
        assert task is not None
        assert await asyncio.to_thread(entered.wait, 2)

        # User starts a new turn and holds the conversation lease across Phase 3 commit.
        live_token = locks.acquire("c1:t1")
        assert live_token is not None
        try:
            release.set()
            report = await task
        finally:
            locks.release("c1:t1", live_token)

    assert report.outcome == "skipped_lock_busy"
    assert graph.update_calls == 0
    latest = graph.get_state({"configurable": {"thread_id": "c1:t1"}})
    assert latest.values["compacted_blocks"] == []
    assert latest.values["history_start_index"] == 0


async def test_race_user_appends_turn_during_llm_commits_without_losing_messages() -> None:
    entered = threading.Event()
    release = threading.Event()
    model = BlockingSummariser(responses=["unused"], entered=entered, release=release)
    settings = _async_settings(history_budget=250, chunk_turns=3, low_watermark=0.6)
    initial_msgs = _long_history(6)
    graph = ThreadSafeFakeGraph(
        states={
            "c1:t1": FakeSnapshot(
                values={
                    "messages": list(initial_msgs),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                }
            )
        }
    )
    locks = ConversationLocks(NullRedis(), ttl_s=30)

    with GraphDeps(settings=settings, fast_model=model) as deps:
        coord = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
        )
        task = coord.schedule("c1:t1")
        assert task is not None
        assert await asyncio.to_thread(entered.wait, 2)

        # While the summariser runs lock-free, a fast user completes Turn 7 (appending 2 messages).
        live_token = locks.acquire("c1:t1")
        assert live_token is not None
        graph.update_state(
            {"configurable": {"thread_id": "c1:t1"}},
            {
                "messages": [
                    HumanMessage(id="h-7", content="Turn 7: brand new question"),
                    AIMessage(id="a-7", content="Turn 7: brand new reply"),
                ]
            },
        )
        locks.release("c1:t1", live_token)

        release.set()
        report = await task

    assert report.outcome == "committed"
    latest = graph.get_state({"configurable": {"thread_id": "c1:t1"}})
    # Turn 7's newly appended messages must remain completely intact in active history!
    assert len(latest.values["messages"]) == len(initial_msgs) + 2
    active = latest.values["messages"][latest.values["history_start_index"] :]
    assert [m.id for m in active[-2:]] == ["h-7", "a-7"]
    assert len(latest.values["compacted_blocks"]) >= 1


async def test_race_inline_fallback_compacts_first_triggers_cas_conflict_abort() -> None:
    entered = threading.Event()
    release = threading.Event()
    model = BlockingSummariser(responses=["unused"], entered=entered, release=release)
    settings = _async_settings()
    graph = ThreadSafeFakeGraph(
        states={
            "c1:t1": FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                }
            )
        }
    )
    locks = ConversationLocks(NullRedis(), ttl_s=30)

    with GraphDeps(settings=settings, fast_model=model) as deps:
        coord = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
        )
        task = coord.schedule("c1:t1")
        assert task is not None
        assert await asyncio.to_thread(entered.wait, 2)

        # Simulate inline fallback (or another worker) committing a frozen block first!
        winning_block = SummaryBlock(
            block_id="blk-winner-1-3",
            turns=(1, 3),
            text="- Winner block written inline.",
            created_at_turn=8,
        )
        graph.update_state(
            {"configurable": {"thread_id": "c1:t1"}},
            {"compacted_blocks": [winning_block], "history_start_index": 6},
        )

        release.set()
        report = await task

    assert report.outcome == "aborted_cas_conflict"
    latest = graph.get_state({"configurable": {"thread_id": "c1:t1"}})
    # Winning inline block must NOT be overwritten!
    assert latest.values["compacted_blocks"] == [winning_block]
    assert latest.values["history_start_index"] == 6


async def test_race_same_thread_deduplication_and_global_capacity_limit() -> None:
    entered_1 = threading.Event()
    entered_2 = threading.Event()
    release = threading.Event()
    calls_lock = threading.Lock()
    call_num = 0

    class TwoSlotSummariser(FakeListChatModel):
        def invoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal call_num
            with calls_lock:
                call_num += 1
                mine = call_num
            if mine == 1:
                entered_1.set()
            elif mine == 2:
                entered_2.set()
            assert release.wait(5)
            return AIMessage(content="- Summarised chunk.")

    settings = _async_settings(max_in_flight=2)
    graph = ThreadSafeFakeGraph(
        states={
            tid: FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                }
            )
            for tid in ("c1:t1", "c2:t2", "c3:t3")
        }
    )
    locks = ConversationLocks(NullRedis(), ttl_s=30)

    with GraphDeps(settings=settings, fast_model=TwoSlotSummariser(responses=["unused"])) as deps:
        coord = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
        )
        t1 = coord.schedule("c1:t1")
        assert t1 is not None
        assert await asyncio.to_thread(entered_1.wait, 2)

        # Duplicate schedule for the same thread is deduped immediately!
        assert coord.schedule("c1:t1") is None

        # Second distinct thread occupies slot 2/2.
        t2 = coord.schedule("c2:t2")
        assert t2 is not None
        assert await asyncio.to_thread(entered_2.wait, 2)

        # Third thread hits bounded global max_in_flight=2 -> skipped_capacity!
        assert coord.schedule("c3:t3") is None
        assert coord.in_flight_threads() == frozenset({"c1:t1", "c2:t2"})

        release.set()
        r1, r2 = await asyncio.gather(t1, t2)
        assert r1.outcome == "committed"
        assert r2.outcome == "committed"
        assert coord.in_flight_threads() == frozenset()

        # Once slots drain, c3:t3 schedules and commits cleanly.
        t3 = coord.schedule("c3:t3")
        assert t3 is not None
        r3 = await t3
        assert r3.outcome == "committed"

    counts = coord.outcome_counts()
    assert counts["deduped"] == 1
    assert counts["skipped_capacity"] == 1
    assert counts["committed"] == 3


async def test_race_pending_interrupt_and_human_mode_never_mutated() -> None:
    entered = threading.Event()
    release = threading.Event()
    model = BlockingSummariser(responses=["unused"], entered=entered, release=release)
    settings = _async_settings()
    graph = ThreadSafeFakeGraph(
        states={
            "c1:interrupted": FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                },
                interrupts=(object(),),
            ),
            "c1:takeover": FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                    "human_mode": False,
                },
            ),
        }
    )
    locks = ConversationLocks(NullRedis(), ttl_s=30)

    with GraphDeps(settings=settings, fast_model=model) as deps:
        coord = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
        )

        # Case A: Pending interrupt (e.g., refund order picker) -> zero LLM calls, aborted.
        r_int = coord.compact_once("c1:interrupted")
        assert r_int.outcome == "aborted_state_changed"
        assert model.calls == 0

        # Case B: Conversation flips to human_mode mid-summarisation -> aborted before commit.
        task = coord.schedule("c1:takeover")
        assert task is not None
        assert await asyncio.to_thread(entered.wait, 2)
        graph.update_state(
            {"configurable": {"thread_id": "c1:takeover"}},
            {"human_mode": True},
        )
        release.set()
        r_takeover = await task

    assert r_takeover.outcome == "aborted_state_changed"
    latest = graph.get_state({"configurable": {"thread_id": "c1:takeover"}})
    assert latest.values["compacted_blocks"] == []
    assert latest.values["history_start_index"] == 0


def test_rewrite_skips_inline_below_ceiling_and_falls_back_above_hard_ceiling() -> None:
    settings = _async_settings(
        history_budget=220, chunk_turns=2, low_watermark=0.5, fallback_mult=1.5
    )
    # hard ceiling = int(220 * 1.5) = 330 tokens.
    model = FakeListChatModel(
        responses=[
            "Rewritten query one",
            "- Compacted summary block.",
            "Rewritten query two",
        ]
    )
    with GraphDeps(settings=settings, fast_model=model) as deps:
        rewrite = make_rewrite_node(deps.models, settings)
        counter = deps.models.context_builder().counter

        # Construct a mid-sized history: > 220 (soft budget) and <= 330 (hard ceiling).
        mid_history = _long_history(3)
        mid_tokens = sum(counter.count_message(m) for m in mid_history)
        assert 220 < mid_tokens <= 330

        state_mid = ConversationState(
            customer_id="CUST-0001",
            messages=[*mid_history, HumanMessage(content="Follow up?")],
        )
        out_mid = rewrite(state_mid)
        assert out_mid["compaction_events"] == 0
        assert out_mid["summariser_calls"] == 0
        assert out_mid["compacted_blocks"] == []

        # Construct a runaway history > 330 tokens -> emergency inline fallback MUST trigger.
        big_history = _long_history(6)
        big_tokens = sum(counter.count_message(m) for m in big_history)
        assert big_tokens > 330

        state_big = ConversationState(
            customer_id="CUST-0001",
            messages=[*big_history, HumanMessage(content="Another follow up?")],
        )
        out_big = rewrite(state_big)
        assert out_big["compaction_events"] >= 1
        assert out_big["history_start_index"] > 0
        assert len(out_big["compacted_blocks"]) >= 1


async def test_api_end_to_end_schedules_async_compaction_without_blocking_next_turn(
    seeded: Any,
) -> None:
    settings, service = seeded
    settings.graph.checkpoint_backend = "memory"
    settings.gate.threshold = 0.5
    settings.api.demo_customer_limit = 2
    settings.api.token_chunk_words = 4
    settings.llm.provider = settings.llm.fast_model = settings.llm.main_model = "fake"
    st = settings.memory.short_term
    st.enabled = True
    st.compaction_enabled = True
    st.async_compaction = True
    st.history_budget = 60
    st.chunk_turns = 2
    st.low_watermark = 0.5
    st.async_compaction_inline_fallback_multiplier = 4.0

    entered = threading.Event()
    release = threading.Event()
    fast_model = MixedFastModel(responses=["unused"], entered=entered, release=release)
    main_model = CoverageFake(responses=["unused"], payload={"parts": [part()]})
    registry = CollectorRegistry()
    deps = GraphDeps(
        settings,
        fast_model=fast_model,
        main_model=main_model,
        retriever=FixedRetriever(evidence(0.99)),
        order_service=service,
    )
    app = create_app(
        ApiDeps(
            settings,
            deps,
            service,
            lambda: True,
            lock_store=NullRedis(),
            metrics_registry=registry,
        )
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as api,
    ):
        api.headers.update(await session_header(api, REQUEST["customer_id"]))
        compactor: AsyncCompactionCoordinator = app.state.async_compactor

        # Turn 1: below budget, fast SSE 200.
        r1 = await api.post(
            "/api/chat",
            json={**REQUEST, "message": "Hello there! " + "word " * 20},
        )
        assert any(name == "done" for name, _ in events(r1))

        # Turn 2: crosses soft budget -> SSE returns 200 IMMEDIATELY while summariser blocks!
        r2 = await api.post(
            "/api/chat",
            json={**REQUEST, "message": "Thanks again! " + "detail " * 25},
        )
        assert any(name == "done" for name, _ in events(r2))
        assert await asyncio.to_thread(entered.wait, 2)

        # Turn 3 on the SAME conversation_id while background summariser is STILL paused:
        # must return HTTP 200 (NEVER 409!) because summariser runs lock-free!
        r3 = await api.post(
            "/api/chat",
            json={**REQUEST, "message": "One quick follow-up!"},
        )
        assert r3.status_code == 200
        assert any(name == "done" for name, _ in events(r3))
        # Duplicate scheduling from Turn 3 while Turn 2's task is running is deduped.
        assert compactor.outcome_counts().get("deduped", 0) >= 1

        # Unblock background summariser and drain cleanly.
        release.set()
        await compactor.drain(timeout_s=5.0)
        assert compactor.outcome_counts().get("committed", 0) == 1
        assert fast_model.summarise_calls == 1

        # Verify Prometheus /metrics exposes low-cardinality async compaction counter.
        metrics_res = await api.get("/metrics")
        assert metrics_res.status_code == 200
        assert 'atlas_async_compaction_total{outcome="committed"} 1.0' in metrics_res.text

        # Confirm checkpoint now holds the frozen L2 block while preserving Turn 3's messages!
        thread_id = f"{REQUEST['customer_id']}:{REQUEST['conversation_id']}"
        snap = compactor.graph.get_state({"configurable": {"thread_id": thread_id}})
        assert len(snap.values["compacted_blocks"]) >= 1
        assert snap.values["history_start_index"] > 0
        active_tail = snap.values["messages"][snap.values["history_start_index"] :]
        assert any(
            isinstance(m, HumanMessage) and "One quick follow-up!" in str(m.content)
            for m in active_tail
        )


async def test_close_drains_and_cancels_cleanly_on_shutdown() -> None:
    entered = threading.Event()
    release = threading.Event()
    model = BlockingSummariser(responses=["unused"], entered=entered, release=release)
    settings = _async_settings()
    graph = ThreadSafeFakeGraph(
        states={
            "c1:t1": FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                }
            )
        }
    )
    locks = ConversationLocks(NullRedis(), ttl_s=30)

    with GraphDeps(settings=settings, fast_model=model) as deps:
        coord = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
        )
        task = coord.schedule("c1:t1")
        assert task is not None
        assert await asyncio.to_thread(entered.wait, 2)

        # Start graceful close while summariser is mid-flight, then let summariser finish.
        close_task = asyncio.create_task(coord.close(timeout_s=2.0))
        await asyncio.sleep(0.02)
        # Scheduling after close is rejected immediately.
        assert coord.schedule("c1:t1") is None
        release.set()
        await close_task

    # Because shutdown began before commit, Phase 3 aborted cleanly without mutating state!
    assert graph.update_calls == 0
    assert coord.outcome_counts().get("aborted_shutdown", 0) >= 1


def test_real_langgraph_checkpointer_cas_commit_preserves_state() -> None:
    """Verify AsyncCompactionCoordinator against a real LangGraph InMemorySaver graph."""
    from langgraph.checkpoint.memory import InMemorySaver

    def echo_node(state: ConversationState) -> dict[str, Any]:
        last = state.messages[-1].content if state.messages else ""
        return {"messages": [AIMessage(content=f"Echo reply for {last}")]}

    builder_graph: StateGraph[ConversationState] = StateGraph(ConversationState)
    builder_graph.add_node("echo", echo_node)
    builder_graph.add_edge(START, "echo")
    builder_graph.add_edge("echo", END)
    compiled = builder_graph.compile(checkpointer=InMemorySaver())

    cfg = {"configurable": {"thread_id": "c1:real-lg"}}
    for t in range(1, 7):
        compiled.invoke(
            {"messages": [HumanMessage(content=f"Turn {t} question " + "content " * 22)]},
            cfg,  # type: ignore[arg-type]
        )

    settings = _async_settings(history_budget=180, chunk_turns=2, low_watermark=0.5)
    model = FakeListChatModel(responses=["- Summarised turns 1 to 2."])
    locks = ConversationLocks(NullRedis(), ttl_s=30)

    with GraphDeps(settings=settings, fast_model=model) as deps:
        coord = AsyncCompactionCoordinator(
            graph=compiled,  # type: ignore[arg-type]
            locks=locks,
            settings=settings,
            models=deps.models,
            builder=deps.models.context_builder(),
        )
        report = coord.compact_once("c1:real-lg")

    assert report.outcome == "committed"
    assert report.compacted_chunks >= 1
    snap = compiled.get_state(cfg)  # type: ignore[arg-type]
    assert len(snap.values["compacted_blocks"]) == report.block_count
    assert snap.values["history_start_index"] == report.active_history_start
    assert len(snap.values["messages"]) == 12


def test_race_two_workers_racing_same_thread_only_one_commits() -> None:
    """Two API workers racing on the same thread via shared locks/checkpoint commit at most once."""
    from concurrent.futures import ThreadPoolExecutor

    barrier = threading.Barrier(2)

    class SynchronizedSummariser(FakeListChatModel):
        def invoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:
            barrier.wait(timeout=5)
            return AIMessage(content="- Summarised turns from racing worker.")

    settings = _async_settings()
    graph = ThreadSafeFakeGraph(
        states={
            "c1:shared": FakeSnapshot(
                values={
                    "messages": _long_history(8),
                    "compacted_blocks": [],
                    "history_start_index": 0,
                }
            )
        }
    )
    shared_locks = ConversationLocks(NullRedis(), ttl_s=30)

    with (
        GraphDeps(settings=settings, fast_model=SynchronizedSummariser(responses=["unused"])) as d1,
        GraphDeps(settings=settings, fast_model=SynchronizedSummariser(responses=["unused"])) as d2,
    ):
        worker_a = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=shared_locks,
            settings=settings,
            models=d1.models,
            builder=d1.models.context_builder(),
        )
        worker_b = AsyncCompactionCoordinator(
            graph=graph,  # type: ignore[arg-type]
            locks=shared_locks,
            settings=settings,
            models=d2.models,
            builder=d2.models.context_builder(),
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(worker_a.compact_once, "c1:shared")
            fb = pool.submit(worker_b.compact_once, "c1:shared")
            ra, rb = fa.result(timeout=5), fb.result(timeout=5)

    outcomes = [ra.outcome, rb.outcome]
    assert outcomes.count("committed") == 1
    loser = next(o for o in outcomes if o != "committed")
    assert loser in {"skipped_lock_busy", "aborted_cas_conflict"}
    assert graph.update_calls == 1
    snap = graph.get_state({"configurable": {"thread_id": "c1:shared"}})
    assert len(snap.values["compacted_blocks"]) >= 1
    assert snap.values["history_start_index"] > 0
