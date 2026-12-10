"""Offline contract tests for the read-only MCP server (commit 36)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from mcp import Client
from sqlalchemy import func, select

from support_agent.config import Settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.graph.intents import Intent
from support_agent.llm import override_chat_model
from support_agent.mcp_server.__main__ import read_only_settings, resolve_customer
from support_agent.mcp_server.server import build_server
from support_agent.mcp_server.tools import AtlasTools, InvalidQuestion
from support_agent.orders.service import OrderService
from support_agent.orders.tables import refund_requests
from test_graph import FixedRetriever, fake

TOOLS = {"ask_support", "list_my_orders", "get_order_status"}


@pytest.fixture(autouse=True)
def offline_main_model() -> Iterator[None]:
    with override_chat_model("main", FakeListChatModel(responses=["unused"])):
        yield


def _customers(service: OrderService) -> tuple[str, str]:
    first, second = service.list_customers(2)
    return first.customer_id, second.customer_id


def _tools(
    settings: Settings, intent: Intent, customer_id: str, threads: list[str]
) -> tuple[GraphDeps, AtlasTools]:
    settings = read_only_settings(settings)
    settings.gate.threshold = 0.5
    deps = GraphDeps(
        settings=settings,
        fast_model=fake(intent),
        retriever=FixedRetriever(),
        allow_untuned_gate=True,
    )

    def thread_id() -> str:
        threads.append(f"mcp-test-{len(threads)}")
        return threads[-1]

    tools = AtlasTools(
        build_graph(deps), deps.guarded_orders(), customer_id, settings.mcp, thread_ids=thread_id
    )
    return deps, tools


def _refund_rows(service: OrderService) -> int:
    with service.repository.connection() as connection:
        return int(connection.execute(select(func.count()).select_from(refund_requests)).scalar())


def test_read_only_settings_turn_off_every_side_write(seeded: tuple[Settings, Any]) -> None:
    settings = seeded[0]
    settings.memory.long_term.enabled = True
    settings.handoff.queue_enabled = True
    settings.online_eval.enabled = True
    settings.graph.checkpoint_backend = "sqlite"
    safe = read_only_settings(settings)
    assert not safe.memory.long_term.enabled
    assert not safe.handoff.queue_enabled
    assert not safe.handoff.human_mode_enabled
    assert not safe.online_eval.enabled
    assert safe.graph.checkpoint_backend == "memory"
    assert settings.handoff.queue_enabled  # the caller's settings are not changed
    assert safe.mcp.stop_before_nodes == ["after_sales"]
    assert safe.planning.defer_after_sales_parts
    assert not settings.planning.defer_after_sales_parts  # chat keeps the after-sales flow


def test_customer_comes_from_cli_or_env_never_empty(
    seeded: tuple[Settings, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = seeded[0]
    monkeypatch.delenv(settings.mcp.customer_id_env, raising=False)
    with pytest.raises(SystemExit):
        resolve_customer(None, settings)
    monkeypatch.setenv(settings.mcp.customer_id_env, " CUST-9 ")
    assert resolve_customer(None, settings) == "CUST-9"
    assert resolve_customer("CUST-1", settings) == "CUST-1"


async def test_tool_list_is_read_only_and_takes_no_customer_argument(
    seeded: tuple[Settings, OrderService],
) -> None:
    settings, service = seeded
    customer, _ = _customers(service)
    deps, tools = _tools(settings, Intent.POLICY_QUESTION, customer, [])
    with deps:
        async with Client(build_server(tools, settings.mcp)) as client:
            listed = (await client.list_tools()).tools
    assert {tool.name for tool in listed} == TOOLS
    for tool in listed:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert "customer_id" not in tool.input_schema.get("properties", {})
    schemas = {tool.name: tool.input_schema.get("properties", {}) for tool in listed}
    assert set(schemas["ask_support"]) == {"question"}
    assert set(schemas["get_order_status"]) == {"order_id"}
    assert schemas["list_my_orders"] == {}


def test_knowledge_question_runs_the_full_graph_through_the_gate(
    seeded: tuple[Settings, OrderService],
) -> None:
    settings, service = seeded
    customer, _ = _customers(service)
    threads: list[str] = []
    deps, tools = _tools(settings, Intent.POLICY_QUESTION, customer, threads)
    with deps:
        reply = tools.ask_support("  How long do I have to return an item?  ")
        # The thread is deleted after the call, so no conversation outlives it.
        assert deps.checkpointer().get_tuple({"configurable": {"thread_id": threads[0]}}) is None
    assert reply.route[:5] == ["input_guard", "rewrite", "classify", "retrieve", "gate"]
    assert reply.route[-1] == "output_guard"
    assert reply.gate is not None
    assert reply.intent == Intent.POLICY_QUESTION.value
    assert reply.reply.strip()
    if reply.status == "handoff":
        assert reply.handoff_reason
        assert "handoff" in reply.route
    else:
        assert reply.gate.passed
        assert "answer" in reply.route


def test_after_sales_stops_before_any_refund_write(
    seeded: tuple[Settings, OrderService],
) -> None:
    settings, service = seeded
    customer, _ = _customers(service)
    order_id = service.list_recent_orders(customer)[0].order_id
    before = _refund_rows(service)
    deps, tools = _tools(settings, Intent.REFUND_REQUEST, customer, [])
    with deps:
        reply = tools.ask_support(f"Please refund order {order_id}, it arrived broken.")
    assert reply.status == "unsupported"
    assert reply.reply == settings.mcp.unsupported_reply
    assert reply.route == ["input_guard", "rewrite", "classify"]
    assert reply.citations == []
    assert _refund_rows(service) == before


def test_empty_and_oversized_questions_are_rejected(
    seeded: tuple[Settings, OrderService],
) -> None:
    settings, service = seeded
    customer, _ = _customers(service)
    deps, tools = _tools(settings, Intent.POLICY_QUESTION, customer, [])
    with deps:
        with pytest.raises(InvalidQuestion):
            tools.ask_support("   ")
        with pytest.raises(InvalidQuestion):
            tools.ask_support("x" * (settings.mcp.max_question_chars + 1))


async def test_order_tools_are_bound_to_the_server_customer(
    seeded: tuple[Settings, OrderService],
) -> None:
    settings, service = seeded
    customer, other = _customers(service)
    own = service.list_recent_orders(customer)
    foreign = service.list_recent_orders(other)[0].order_id
    deps, tools = _tools(settings, Intent.ORDER_STATUS, customer, [])
    with deps:
        async with Client(build_server(tools, settings.mcp)) as client:
            listed = await client.call_tool("list_my_orders", {})
            mine = await client.call_tool("get_order_status", {"order_id": own[0].order_id})
            theirs = await client.call_tool("get_order_status", {"order_id": foreign})
            empty = await client.call_tool("ask_support", {"question": " "})
    assert not listed.is_error
    assert listed.structured_content is not None
    assert [row["order_id"] for row in listed.structured_content["orders"]] == [
        order.order_id for order in own
    ]
    assert not mine.is_error
    assert mine.structured_content is not None
    assert mine.structured_content["order"]["order_id"] == own[0].order_id
    assert mine.structured_content["order"]["total"] == str(own[0].total)
    # Another customer's order looks exactly like a missing one.
    assert theirs.is_error
    assert "Order not found for this customer." in theirs.content[0].text  # type: ignore[union-attr]
    assert foreign not in theirs.content[0].text  # type: ignore[union-attr]
    assert empty.is_error


class _StubGraph:
    """A finished turn as the graph returns it; only the reply mapping is under test."""

    checkpointer = None

    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["interrupt_before"] == ["after_sales"]
        return self.result

    def get_state(self, config: Any) -> Any:
        return type("Snapshot", (), {"next": ()})()


@pytest.mark.parametrize(
    ("answer_status", "has_handoff", "expected"),
    [
        ("answered", False, "answered"),
        ("partial", True, "partial"),
        ("handoff", True, "handoff"),
    ],
)
def test_reply_status_separates_partial_from_handoff(
    seeded: tuple[Settings, OrderService], answer_status: str, has_handoff: bool, expected: str
) -> None:
    settings = read_only_settings(seeded[0])
    result: dict[str, Any] = {
        "answer": "Returns are accepted within 30 days [1].",
        "answer_status": answer_status,
        "citations": [
            {"n": 1, "chunk_id": "c", "section_id": "returns.s", "heading_path": "Returns"}
        ],
        "trace": ["input_guard", "rewrite", "plan", "classify", "retrieve_part"],
        "handoff": {"reason": "unsupported_part"} if has_handoff else None,
    }
    tools = AtlasTools(_StubGraph(result), seeded[1], "CUST-0001", settings.mcp)
    reply = tools.ask_support("Return window? Also, when does my replacement arrive?")
    assert reply.status == expected
    assert reply.citations[0].section_id == "returns.s"
    assert reply.handoff_reason == ("unsupported_part" if has_handoff else None)
