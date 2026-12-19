"""Compile the fixed rewrite → classify → path workflow with checkpointing."""

import logging
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from support_agent.cache.metrics import collect_cache_events
from support_agent.context.builder import collect_context_records
from support_agent.graph.deps import GraphDeps
from support_agent.graph.intents import INTENT_TO_PATH, PATH_NODES, Path, routed_path
from support_agent.graph.nodes.classify import Classifier
from support_agent.graph.nodes.complaint import ComplaintPath
from support_agent.graph.nodes.eligibility import EligibilityReply
from support_agent.graph.nodes.fixed import fixed_reply
from support_agent.graph.nodes.ground import GroundingPath
from support_agent.graph.nodes.input_guard import InputGuard
from support_agent.graph.nodes.knowledge import KnowledgePath, route_after_gate
from support_agent.graph.nodes.operational_part import start_operational
from support_agent.graph.nodes.order_clarify import (
    ProductCheck,
    StatusCheck,
    route_product_check,
    route_status_check,
)
from support_agent.graph.nodes.output_guard import OutputGuard
from support_agent.graph.nodes.part_retrieval import PartKnowledgeRetrieval, route_after_parts_gate
from support_agent.graph.nodes.plan import Planner
from support_agent.graph.nodes.refund import RefundPath
from support_agent.graph.nodes.refund_confirm import RefundConfirm
from support_agent.graph.nodes.rewrite import make_rewrite_node, reset_turn
from support_agent.graph.nodes.tools_path import ToolsPath
from support_agent.graph.parts import PartRetrievalRequest
from support_agent.graph.state import ConversationState
from support_agent.reliability.events import collect_events

logger = logging.getLogger(__name__)


def route_by_path(state: ConversationState) -> str:
    """Select the fixed path after classification without adding a trace node."""
    if state.path is None:
        raise ValueError("Classification must set a path before routing")
    path = routed_path(state.path, state.own_order)
    return "retrieve" if path == Path.KNOWLEDGE else PATH_NODES[path]


def dispatch_after_classify(state: ConversationState) -> str | list[Send]:
    if state.route_source != "parts":
        return route_by_path(state)
    return [
        Send(
            "retrieve_part",
            PartRetrievalRequest(
                index=index, text=part.text, rewritten_query=state.rewritten_query
            ),
        )
        for index, part in enumerate(state.parts)
        if part.intent is not None and INTENT_TO_PATH[part.intent] == Path.KNOWLEDGE
    ]


def route_after_knowledge(state: ConversationState) -> str:
    """After the knowledge parts' reply, run the split-off operational part, if any."""
    return "operational_part" if state.operational_part is not None else "output_guard"


def route_after_tools(state: ConversationState) -> str:
    """A question the order loop did not treat as a lookup goes through retrieval."""
    return "retrieve" if state.fallback_to_knowledge else "output_guard"


def route_refund_identify(state: ConversationState) -> str:
    return "refund_load" if state.refund_order_id else "output_guard"


def route_refund_confirmed(state: ConversationState) -> str:
    """A confirm goes to the act step and a decline to the decide-only reply.

    With no card shown, a refund request keeps its act step (a no, a handoff or a pending
    notice), and an own-order policy question gets the decision as a reply (commit 38). So an
    own-order question writes a refund request only after the customer confirms (commit 40).
    """
    if state.refund_confirmed is not None:
        return "refund_act" if state.refund_confirmed else "eligibility_reply"
    return "eligibility_reply" if state.own_order else "refund_act"


def route_refund_policy(state: ConversationState) -> str:
    return "refund_decide" if state.gate is not None and state.gate.passed else "output_guard"


def _stub(path: Path, name: str) -> Callable[[ConversationState], dict[str, Any]]:
    def run(state: ConversationState) -> dict[str, Any]:
        answer = f"[path {path.value} not implemented]"
        return {
            "answer": answer,
            "messages": [AIMessage(content=answer)],
            "trace": [*state.trace, name],
        }

    return run


def _recording_node(
    node: Callable[[ConversationState], dict[str, Any]],
    *,
    publishes_reply: bool,
) -> Callable[[ConversationState], dict[str, Any]]:
    def run(state: ConversationState) -> dict[str, Any]:
        with (
            collect_events() as events,
            collect_cache_events() as cache_events,
            collect_context_records() as context_calls,
        ):
            update = node(state)
        if not publishes_reply and update.get("answer"):
            # Keep unchecked drafts out of the history even if the graph stops here.
            update["messages"] = [
                message
                for message in update.get("messages", [])
                if not isinstance(message, AIMessage)
            ]
        if events:
            update["reliability_events"] = [
                *update.get("reliability_events", state.reliability_events),
                *events,
            ]
            models = dict(update.get("answered_by_model", state.answered_by_model))
            for event in events:
                if event.role and event.model and event.error_type is None:
                    models[event.call_site] = event.model
            update["answered_by_model"] = models
        if cache_events:
            update["cache_events"] = [
                *update.get("cache_events", state.cache_events),
                *cache_events,
            ]
        if context_calls:
            update["context_calls"] = [
                *update.get("context_calls", state.context_calls),
                *context_calls,
            ]
        return update

    return run


def build_graph(deps: GraphDeps) -> CompiledStateGraph[ConversationState, None, Any, Any]:
    """The dependency owner must remain open for the graph's entire lifetime."""
    graph = StateGraph(ConversationState)

    def add_node(name: str, node: Callable[[ConversationState], dict[str, Any]]) -> None:
        graph.add_node(
            name, RunnableLambda(_recording_node(node, publishes_reply=name == "output_guard"))
        )

    def human_mode_node(state: ConversationState) -> dict[str, Any]:
        """Forward customer messages directly to the active handoff without calling any LLM."""
        text = ""
        if state.messages and isinstance(state.messages[-1].content, str):
            text = state.messages[-1].content.strip()
        queue = deps.handoff_queue()
        delivery_failed = False
        if queue is not None and state.active_handoff_id and text:
            try:
                queue.add_message(
                    state.active_handoff_id,
                    sender="customer",
                    author=state.customer_id or "customer",
                    text=text,
                )
            except Exception as error:
                # The ack below promises delivery; the failure must not be silent.
                delivery_failed = True
                logger.error(
                    "Customer message not added to handoff %s: %s",
                    state.active_handoff_id,
                    type(error).__name__,
                )
        ack = deps.settings.handoff.human_mode_ack
        return {
            **reset_turn(),
            "answer": ack,
            "messages": [AIMessage(content=ack)],
            "human_mode": True,
            "active_handoff_id": state.active_handoff_id,
            "handoff_delivery_failed": delivery_failed,
            "trace": [*state.trace, "human_mode"],
        }

    graph.add_node(
        "human_mode",
        RunnableLambda(_recording_node(human_mode_node, publishes_reply=True)),
    )
    add_node("input_guard", InputGuard(deps))
    add_node(
        "rewrite",
        make_rewrite_node(
            deps.models,
            deps.settings,
            memory_store_provider=deps.long_term_memory,
        ),
    )
    add_node("classify", Classifier(None, deps.settings, models=deps.models))
    graph.add_conditional_edges(
        START,
        lambda state: "human_mode" if state.human_mode else "input_guard",
        ["human_mode", "input_guard"],
    )
    graph.add_edge("human_mode", END)
    graph.add_conditional_edges(
        "input_guard",
        lambda state: "output_guard" if state.input_guard_action == "block" else "rewrite",
        ["rewrite", "output_guard"],
    )
    if deps.settings.planning.enabled:
        add_node("plan", Planner(deps))
        graph.add_edge("rewrite", "plan")
        graph.add_edge("plan", "classify")
    else:
        graph.add_edge("rewrite", "classify")
    graph.add_conditional_edges(
        "classify",
        dispatch_after_classify,
        [name for path, name in PATH_NODES.items() if path != Path.KNOWLEDGE]
        + ["retrieve", "retrieve_part"],
    )
    implementations: dict[Path, Callable[[ConversationState], dict[str, Any]]] = {
        Path.TOOLS: ToolsPath(deps),
        Path.COMPLAINT: ComplaintPath(deps),
        Path.FIXED: fixed_reply,
    }
    knowledge = KnowledgePath(deps)
    refund = RefundPath(deps)
    parts = PartKnowledgeRetrieval(deps)
    graph.add_node(
        "retrieve_part", RunnableLambda(parts.retrieve_part), input_schema=PartRetrievalRequest
    )
    add_node("merge", parts.merge)
    add_node("gate_parts", parts.gate_parts)
    graph.add_edge("retrieve_part", "merge")
    graph.add_edge("merge", "gate_parts")
    graph.add_conditional_edges("gate_parts", route_after_parts_gate, ["answer", "handoff"])
    add_node("retrieve", knowledge.retrieve)
    add_node("gate", knowledge.gate)
    add_node("answer", knowledge.answer)
    add_node("handoff", knowledge.handoff)
    graph.add_conditional_edges(
        "retrieve",
        lambda state: "output_guard" if state.answer_cache_hit else "gate",
        ["gate", "output_guard"],
    )
    graph.add_conditional_edges("gate", route_after_gate, ["answer", "handoff"])
    if deps.settings.grounding.enabled:
        add_node("ground", GroundingPath(deps))
        graph.add_conditional_edges(
            "answer",
            lambda state: "ground" if state.grounding_drafts else route_after_knowledge(state),
            ["ground", "operational_part", "output_guard"],
        )
        graph.add_conditional_edges(
            "ground", route_after_knowledge, ["operational_part", "output_guard"]
        )
    else:
        graph.add_conditional_edges(
            "answer", route_after_knowledge, ["operational_part", "output_guard"]
        )
    graph.add_conditional_edges(
        "handoff", route_after_knowledge, ["operational_part", "output_guard"]
    )
    add_node("operational_part", start_operational)
    graph.add_conditional_edges(
        "operational_part",
        route_by_path,
        [name for path, name in PATH_NODES.items() if path != Path.KNOWLEDGE],
    )
    add_node("refund_load", refund.load_order)
    add_node("refund_retrieve", refund.retrieve_policy)
    add_node("refund_decide", refund.decide)
    add_node("refund_act", refund.act)
    # 41: a picked order that is not delivered gets a "did you mean another order?" card.
    add_node("refund_status_check", StatusCheck(refund))
    graph.add_edge("refund_load", "refund_status_check")
    graph.add_conditional_edges(
        "refund_status_check",
        route_status_check,
        ["refund_load", "refund_retrieve", "output_guard"],
    )
    graph.add_conditional_edges(
        "refund_retrieve", route_refund_policy, ["refund_decide", "output_guard"]
    )
    add_node("eligibility_reply", EligibilityReply(refund))
    # Every checked decision passes the card step; it shows a card only where a write follows.
    graph.add_edge("refund_decide", "refund_confirm")
    add_node("refund_confirm", RefundConfirm(refund))
    graph.add_conditional_edges(
        "refund_confirm", route_refund_confirmed, ["refund_act", "eligibility_reply"]
    )
    graph.add_edge("refund_act", "output_guard")
    graph.add_edge("eligibility_reply", "output_guard")
    for path, name in PATH_NODES.items():
        if path == Path.KNOWLEDGE:
            continue
        if path == Path.AFTER_SALES:
            # 41: the entry node asks back when the named product is in no order.
            add_node(name, ProductCheck(refund))
            graph.add_conditional_edges(
                name, route_product_check, ["refund_identify", "output_guard"]
            )
            add_node("refund_identify", refund.identify_order)
            graph.add_conditional_edges(
                "refund_identify", route_refund_identify, ["refund_load", "output_guard"]
            )
            continue
        add_node(name, implementations.get(path, _stub(path, name)))
        if path == Path.TOOLS:
            graph.add_conditional_edges(name, route_after_tools, ["retrieve", "output_guard"])
        else:
            graph.add_edge(name, "output_guard")
    add_node("output_guard", OutputGuard(deps))
    graph.add_edge("output_guard", END)
    return graph.compile(checkpointer=deps.checkpointer())
