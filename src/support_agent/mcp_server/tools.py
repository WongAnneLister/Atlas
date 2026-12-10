"""Tool logic with no MCP imports, so contract tests can call it directly.

Every knowledge answer comes from the compiled graph, so it passes the same input guard,
evidence gate and output guard as the chat API. The server never returns raw chunks.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol
from uuid import uuid4

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from support_agent.gate.evidence import GateResult
from support_agent.graph.state import CitationRecord
from support_agent.mcp_server.models import (
    CitationView,
    GateView,
    OrderList,
    OrderStatusReply,
    OrderSummary,
    ReplyStatus,
    SupportReply,
    TrackingView,
)
from support_agent.mcp_server.settings import McpSettings
from support_agent.orders.models import Order, Shipment

logger = logging.getLogger(__name__)


class InvalidQuestion(ValueError):
    """The question is empty or longer than the configured limit."""


class OrderReader(Protocol):
    def list_recent_orders(self, customer_id: str) -> list[Order]: ...

    def get_order(self, order_id: str, customer_id: str) -> Order: ...

    def get_tracking(self, order_id: str, customer_id: str) -> Shipment | None: ...


class SupportGraph(Protocol):
    checkpointer: Any

    def invoke(self, input: Any, config: RunnableConfig | None = None, **kwargs: Any) -> Any: ...

    def get_state(self, config: RunnableConfig) -> Any: ...


def _reason(value: Any) -> str | None:
    reason = value.get("reason") if isinstance(value, dict) else getattr(value, "reason", None)
    return getattr(reason, "value", reason) if reason is not None else None


def _gate(value: Any) -> GateView | None:
    if value is None:
        return None
    gate = GateResult.model_validate(value)
    return GateView(
        passed=gate.passed, score=gate.score, threshold=gate.threshold, reason=gate.reason
    )


def _citations(values: list[Any]) -> list[CitationView]:
    records = [CitationRecord.model_validate(value) for value in values]
    return [
        CitationView(n=item.n, section_id=item.section_id, heading_path=item.heading_path)
        for item in records
    ]


class AtlasTools:
    """One customer per server process. The id is bound here, never read from tool arguments."""

    def __init__(
        self,
        graph: SupportGraph,
        orders: OrderReader,
        customer_id: str,
        settings: McpSettings,
        *,
        thread_ids: Callable[[], str] | None = None,
    ) -> None:
        self._graph = graph
        self._orders = orders
        self._customer_id = customer_id
        self._settings = settings
        self._thread_ids = thread_ids or (lambda: f"{settings.thread_prefix}-{uuid4().hex}")

    def ask_support(self, question: str) -> SupportReply:
        text = question.strip()
        if not text:
            raise InvalidQuestion("question must not be empty")
        if len(text) > self._settings.max_question_chars:
            raise InvalidQuestion(
                f"question is longer than {self._settings.max_question_chars} characters"
            )
        thread_id = self._thread_ids()
        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        stop = list(self._settings.stop_before_nodes)
        try:
            result = self._graph.invoke(
                {"messages": [HumanMessage(content=text)], "customer_id": self._customer_id},
                config,
                interrupt_before=stop,
            )
            pending = tuple(self._graph.get_state(config).next)
        finally:
            self._forget(thread_id)
        return self._reply(result, stopped=bool(result.get("__interrupt__")) or bool(pending))

    def list_my_orders(self) -> OrderList:
        orders = self._orders.list_recent_orders(self._customer_id)
        return OrderList(orders=[OrderSummary.from_order(order) for order in orders])

    def get_order_status(self, order_id: str) -> OrderStatusReply:
        # OrderNotFound covers both a missing order and another customer's order.
        order = self._orders.get_order(order_id.strip(), self._customer_id)
        shipment = self._orders.get_tracking(order.order_id, self._customer_id)
        return OrderStatusReply(
            order=OrderSummary.from_order(order),
            tracking=TrackingView.from_shipment(shipment) if shipment else None,
        )

    def _reply(self, result: dict[str, Any], *, stopped: bool) -> SupportReply:
        route = list(result.get("trace", []))
        intent = result.get("intent")
        intent_name = getattr(intent, "value", intent)
        if stopped:
            # The graph paused before a node that could write; nothing after it ran.
            return SupportReply(
                status="unsupported",
                reply=self._settings.unsupported_reply,
                citations=[],
                handoff_reason=None,
                intent=intent_name,
                gate=None,
                route=route,
            )
        handoff = result.get("handoff")
        status: ReplyStatus = "answered"
        if result.get("answer_status") == "partial":
            status = "partial"
        elif handoff is not None:
            status = "handoff"
        return SupportReply(
            status=status,
            reply=str(result.get("answer", "")),
            citations=_citations(result.get("citations", [])),
            handoff_reason=_reason(handoff) if handoff is not None else None,
            intent=intent_name,
            gate=_gate(result.get("gate")),
            route=route,
        )

    def _forget(self, thread_id: str) -> None:
        checkpointer = getattr(self._graph, "checkpointer", None)
        if checkpointer is None:
            return
        try:
            checkpointer.delete_thread(thread_id)
        except Exception as error:  # A leftover in-memory thread is not worth failing a reply.
            logger.warning("MCP thread cleanup failed: %s", type(error).__name__)
