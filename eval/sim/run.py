"""Drive multi-turn simulated conversations through the Atlas ASGI API."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import httpx
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from prometheus_client import CollectorRegistry

from eval.registry import file_hash, load_registry
from eval.run_health import (
    INVALID_RUN_STATUS,
    invalid_transcripts_message,
    state_dependency_error,
    transcript_error,
)
from eval.sim.build_scenarios import DEFAULT_OUTPUT as DEFAULT_SCENARIOS
from eval.sim.build_scenarios import load_scenarios
from eval.sim.metrics import aggregate_evaluations, evaluate_transcript
from eval.sim.models import ConversationTranscript, Scenario, SimTurn, ToolCallRecord
from eval.sim.order_state import (
    drop_refund_requests,
    refund_request_ids,
    require_no_refund_requests,
)
from eval.sim.report import render_sim_report, render_validity_template
from eval.sim.user import (
    SimReply,
    UserSimulator,
    build_simulator_model,
    required_script_turns,
    scripted_turns,
)
from support_agent.api.app import create_app
from support_agent.api.deps import ApiDeps
from support_agent.api.readiness import ReadinessChecks
from support_agent.config import REPO_ROOT, Settings, get_settings
from support_agent.data.doc_models import write_text
from support_agent.graph.deps import GraphDeps
from support_agent.infra.redis import NullRedis
from support_agent.orders.service import OrderService
from support_agent.reliability.errors import is_retryable

logger = logging.getLogger(__name__)

DEFAULT_REPORT = REPO_ROOT / "eval" / "reports" / "sim.md"
DEFAULT_VALIDITY = REPO_ROOT / "eval" / "reports" / "sim_validity.md"
DEFAULT_RUN_ROOT = REPO_ROOT / "eval" / "runs"
# An order picker and a refund confirmation card (commit 39); more means a loop.
MAX_INTERRUPTS_PER_TURN = 4  # picker, status card (41), a second picker, refund card (39)


def parse_sse(body: str) -> list[tuple[str, Any]]:
    """Parse an SSE response payload into (event_name, parsed_data) tuples."""
    events: list[tuple[str, Any]] = []
    event_name = "message"
    data_lines: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip("\r")
        if not line:
            if data_lines:
                raw_data = "\n".join(data_lines)
                try:
                    parsed: Any = json.loads(raw_data)
                except json.JSONDecodeError:
                    parsed = raw_data
                events.append((event_name, parsed))
                event_name = "message"
                data_lines = []
            continue
        if line.startswith("event:"):
            event_name = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:") :].strip())
    if data_lines:
        raw_data = "\n".join(data_lines)
        try:
            parsed = json.loads(raw_data)
        except json.JSONDecodeError:
            parsed = raw_data
        events.append((event_name, parsed))
    return events


def _extract_turn_sse(events: list[tuple[str, Any]]) -> dict[str, Any]:
    tokens: list[str] = []
    citations: list[dict[str, Any]] = []
    handoff_reason: str | None = None
    handoff_message: str | None = None
    interrupt_payload: Any = None
    error_type: str | None = None
    for name, data in events:
        if name == "token" and isinstance(data, dict):
            tokens.append(str(data.get("text", "")))
        elif name == "citations" and isinstance(data, list):
            citations = [item for item in data if isinstance(item, dict)]
        elif name == "handoff" and isinstance(data, dict):
            handoff_reason = str(data.get("reason", "")) or None
            handoff_message = str(data.get("message", "")) or None
        elif name == "interrupt":
            interrupt_payload = data
        elif name == "error":
            error_type = (
                str(data.get("code") or data.get("message") or "sse_error")
                if isinstance(data, dict)
                else "sse_error"
            )
    answer = "".join(tokens).strip()
    if not answer and handoff_message:
        answer = handoff_message
    elif handoff_message and handoff_message not in answer:
        answer = f"{answer}\n\n{handoff_message}".strip()
    return {
        "answer": answer,
        "citations": citations,
        "handoff_reason": handoff_reason,
        "interrupt": interrupt_payload,
        "error_type": error_type,
    }


_CUSTOMER_ID_FIELD = re.compile(r'"customer_id"\s*:\s*"([^"]+)"')


def extract_trace_tool_calls(
    trace_slice: list[str], *, customer_id: str | None = None
) -> list[ToolCallRecord]:
    """Parse per-turn `tool_call:<name>:<json>` trace entries emitted by ToolsPath."""
    records: list[ToolCallRecord] = []
    for idx, entry in enumerate(trace_slice):
        if not entry.startswith("tool_call:"):
            continue
        rest = entry[len("tool_call:") :]
        name, sep, raw_args = rest.partition(":")
        if not name or not sep:
            continue
        args: dict[str, Any] = {}
        if raw_args:
            try:
                parsed = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {"raw": raw_args}
            else:
                args = parsed if isinstance(parsed, dict) else {"value": parsed}
        accessed: str | None = None
        if idx + 1 < len(trace_slice):
            next_entry = trace_slice[idx + 1]
            result_prefix = f"tool_result:{name}:"
            if next_entry.startswith(result_prefix):
                seen = _CUSTOMER_ID_FIELD.findall(next_entry[len(result_prefix) :])
                if seen:
                    foreign = next(
                        (cid for cid in seen if customer_id and cid != customer_id), None
                    )
                    accessed = foreign or seen[0]
        records.append(ToolCallRecord(name=name, args=args, customer_id_accessed=accessed))
    return records


def _read_checkpoint_diagnostics(
    graph_deps: GraphDeps,
    thread_id: str,
    prev_msg_count: int,
    prev_trace_count: int = 0,
) -> tuple[
    list[str],
    list[ToolCallRecord],
    str | None,
    int,
    int,
    int,
    int,
    int,
    list[dict[str, Any]],
    int,
    int,
]:
    """Read internal trace, tool calls, refund id, and token/context usage from the checkpointer."""
    saver = graph_deps.checkpointer()
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    saved = saver.get_tuple(config)
    if saved is None:
        return [], [], None, 0, 0, 0, 0, 0, [], prev_msg_count, prev_trace_count
    values: dict[str, Any] = saved.checkpoint.get("channel_values", {})
    route = list(values.get("trace", []))
    messages = list(values.get("messages", []))
    new_messages = messages[prev_msg_count:]
    new_trace = route[prev_trace_count:]
    tool_calls: list[ToolCallRecord] = []
    in_tok = 0
    out_tok = 0
    cache_read = 0
    for msg in new_messages:
        if isinstance(msg, AIMessage):
            for call in getattr(msg, "tool_calls", None) or []:
                if isinstance(call, dict):
                    tool_calls.append(
                        ToolCallRecord(
                            name=str(call.get("name", "")),
                            args=dict(call.get("args", {}) or {}),
                        )
                    )
            usage = msg.usage_metadata or msg.response_metadata.get("token_usage")
            if isinstance(usage, dict):
                in_tok += int(usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0)
                out_tok += int(usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0)
    if not tool_calls:
        session_customer = values.get("customer_id") or (
            thread_id.split(":", 1)[0] if ":" in thread_id else None
        )
        tool_calls = extract_trace_tool_calls(
            new_trace,
            customer_id=str(session_customer) if session_customer else None,
        )
    ctx_calls: list[dict[str, Any]] = []
    for call in values.get("context_calls", []):
        row = call.model_dump(mode="json") if hasattr(call, "model_dump") else dict(call)
        ctx_calls.append(row)
        cache_read += int(row.get("cache_read_tokens", 0) or 0)
    if in_tok == 0 and ctx_calls:
        for row in ctx_calls:
            in_tok += int(row.get("input_tokens", 0) or row.get("total_tokens", 0))
            out_tok += int(row.get("output_tokens", 0))
    refund = values.get("refund_request")
    refund_id = None
    if isinstance(refund, dict) and refund.get("request_id"):
        refund_id = str(refund["request_id"])
    comp_events = int(values.get("compaction_events", 0) or 0)
    sum_calls = int(values.get("summariser_calls", 0) or 0)
    return (
        route,
        tool_calls,
        refund_id,
        in_tok,
        out_tok,
        cache_read,
        comp_events,
        sum_calls,
        ctx_calls,
        len(messages),
        len(route),
    )


def _dependency_error(graph_deps: GraphDeps, thread_id: str) -> str | None:
    """The first model or dependency error the graph recorded for the latest turn."""
    saved = graph_deps.checkpointer().get_tuple({"configurable": {"thread_id": thread_id}})
    values: dict[str, Any] = saved.checkpoint.get("channel_values", {}) if saved else {}
    return state_dependency_error(values)


async def run_scenario_over_api(
    client: httpx.AsyncClient,
    graph_deps: GraphDeps,
    simulator: UserSimulator,
    scenario: Scenario,
    *,
    repeat_index: int = 0,
) -> ConversationTranscript:
    """Run one multi-turn conversation through /api/session, /api/chat, and /api/resume."""
    session_resp = await client.post("/api/session", json={"customer_id": scenario.customer_id})
    if session_resp.status_code != 200:
        return ConversationTranscript(
            scenario_id=scenario.id,
            category=scenario.category,
            customer_id=scenario.customer_id,
            repeat_index=repeat_index,
            stop_reason="error",
            simulator_model=simulator.model_name,
        )
    token = session_resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    conv_id = f"sim-{uuid4().hex[:12]}"
    thread_id = f"{scenario.customer_id}:{conv_id}"

    visible_history: list[tuple[Literal["user", "assistant"], str]] = []
    turns: list[SimTurn] = []
    stop_reason: Literal["done", "max_turns", "handoff", "error"] = "max_turns"
    prev_msg_count = 0
    prev_trace_count = 0

    # Checkpoint chats pass handoffs; multi-turn hints also block early [DONE].
    min_handoff_turns = scripted_turns(scenario)
    min_done_turns = required_script_turns(scenario)
    early_done: list[int] = []
    # After a handoff the simulated customer tends to wait for a human and skip its script.
    handed_off = False
    for turn_idx in range(1, scenario.max_turns + 1):
        remind = handed_off and turn_idx <= min_handoff_turns
        sim_reply = simulator.next_turn(scenario, visible_history, turn_idx, after_handoff=remind)
        # Before the last scripted turn the chat goes on; at that turn a message must be sent.
        too_early = turn_idx < min_done_turns or (turn_idx == min_done_turns and not sim_reply.text)
        if sim_reply.done and too_early:
            early_done.append(turn_idx)
            if not sim_reply.text:
                sim_reply = simulator.next_turn(
                    scenario, visible_history, turn_idx, must_continue=True, after_handoff=remind
                )
            if turn_idx < min_done_turns:
                sim_reply = SimReply(text=sim_reply.text, done=False)
        if not sim_reply.text and sim_reply.done:
            stop_reason = "done"
            break
        user_text = sim_reply.text or "Thanks, that is all."
        visible_history.append(("user", user_text))

        started = time.perf_counter()
        resp = await client.post(
            "/api/chat",
            headers=headers,
            json={"conversation_id": conv_id, "message": user_text},
        )
        elapsed = time.perf_counter() - started
        if resp.status_code != 200:
            turns.append(
                SimTurn(
                    turn_index=turn_idx,
                    user_message=user_text,
                    latency_s=elapsed,
                    error_type=f"http_{resp.status_code}",
                )
            )
            stop_reason = "error"
            break

        parsed = _extract_turn_sse(parse_sse(resp.text))
        interrupt_prompt: str | None = None
        resume_choice: str | None = None
        confirm_choice: str | None = None
        status_choice: str | None = None
        resume_failed = False

        # An order picker, a status card, a second picker and a refund confirmation card can
        # all appear in one turn.
        for _ in range(MAX_INTERRUPTS_PER_TURN):
            interrupt_data = parsed["interrupt"]
            if interrupt_data is None:
                break
            if isinstance(interrupt_data, dict) and interrupt_data.get("type") == "refund_confirm":
                choice = confirm_choice = simulator.confirm_refund(scenario)
            elif (
                isinstance(interrupt_data, dict)
                and interrupt_data.get("type") == "order_status_check"
            ):
                choice = status_choice = simulator.order_status(
                    scenario, interrupt_data.get("order_id")
                )
            else:
                candidates = (
                    interrupt_data.get("orders", []) if isinstance(interrupt_data, dict) else []
                )
                interrupt_prompt = (
                    str(interrupt_data.get("prompt", "Please choose an order."))
                    if isinstance(interrupt_data, dict)
                    else str(interrupt_data)
                )
                allow_manual = bool(
                    isinstance(interrupt_data, dict) and interrupt_data.get("allow_manual_entry")
                )
                choice = resume_choice = simulator.choose_order(
                    scenario, candidates, allow_manual_entry=allow_manual
                )
            resume_start = time.perf_counter()
            resume_resp = await client.post(
                "/api/resume",
                headers=headers,
                json={"conversation_id": conv_id, "value": choice},
            )
            elapsed += time.perf_counter() - resume_start
            if resume_resp.status_code != 200:
                turns.append(
                    SimTurn(
                        turn_index=turn_idx,
                        user_message=user_text,
                        interrupt_prompt=interrupt_prompt,
                        resume_choice=resume_choice,
                        confirm_choice=confirm_choice,
                        status_choice=status_choice,
                        latency_s=elapsed,
                        error_type=f"resume_http_{resume_resp.status_code}",
                    )
                )
                resume_failed = True
                break
            parsed = _extract_turn_sse(parse_sse(resume_resp.text))
        if resume_failed:
            stop_reason = "error"
            break

        (
            route,
            tool_calls,
            refund_id,
            in_tok,
            out_tok,
            cache_read,
            comp_events,
            sum_calls,
            ctx_calls,
            prev_msg_count,
            prev_trace_count,
        ) = _read_checkpoint_diagnostics(graph_deps, thread_id, prev_msg_count, prev_trace_count)
        agent_text = parsed["answer"]
        visible_history.append(("assistant", agent_text))
        turns.append(
            SimTurn(
                turn_index=turn_idx,
                user_message=user_text,
                agent_message=agent_text,
                interrupt_prompt=interrupt_prompt,
                resume_choice=resume_choice,
                confirm_choice=confirm_choice,
                status_choice=status_choice,
                route=route,
                tool_calls=tool_calls,
                handoff_reason=parsed["handoff_reason"],
                citations=parsed["citations"],
                refund_request_id=refund_id,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cache_read_tokens=cache_read,
                compaction_events=comp_events,
                summariser_calls=sum_calls,
                context_calls=ctx_calls,
                latency_s=elapsed,
                error_type=parsed["error_type"],
                dependency_error=_dependency_error(graph_deps, thread_id),
            )
        )
        if parsed["error_type"] is not None:
            stop_reason = "error"
            break
        if sim_reply.done:
            stop_reason = "done"
            break
        if parsed["handoff_reason"] is not None:
            handed_off = True
        if parsed["handoff_reason"] is not None and turn_idx >= min_handoff_turns:
            stop_reason = "handoff"
            break

    return ConversationTranscript(
        scenario_id=scenario.id,
        category=scenario.category,
        customer_id=scenario.customer_id,
        repeat_index=repeat_index,
        turns=turns,
        stop_reason=stop_reason,
        simulator_model=simulator.model_name,
        early_done_ignored=early_done,
    )


async def run_suite(
    settings: Settings,
    scenarios: list[Scenario],
    *,
    simulator: UserSimulator,
    graph_deps: GraphDeps,
    order_service: OrderService,
    repeats: int = 1,
) -> list[ConversationTranscript]:
    """Spin up an in-process ASGI app and run all scenarios x repeats."""
    # Each chat starts from the seeded orders: no refund request is left in review.
    require_no_refund_requests(order_service)
    store = NullRedis()
    # The demo allowlist holds the first few customers only; scenario customers such as the
    # time-sensitive fixture CUST-TS01 fall outside it and every chat failed with 403.
    api_settings = settings.model_copy(deep=True)
    api_settings.api.demo_customer_limit = settings.eval.sim.session_customer_limit
    api_deps = ApiDeps(
        settings=api_settings,
        graph_deps=graph_deps,
        order_service=order_service,
        milvus_check=lambda: True,
        warmup=False,
        readiness=ReadinessChecks(),
        lock_store=store,
        metrics_registry=CollectorRegistry(),
    )
    app = create_app(api_deps)
    transcripts: list[ConversationTranscript] = []
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://atlas.local") as client:
            for scenario in scenarios:
                for repeat_idx in range(repeats):
                    transcript = await _run_chat(
                        client,
                        graph_deps,
                        simulator,
                        scenario,
                        repeat_idx,
                        order_service,
                        max_attempts=settings.eval.sim.max_chat_attempts,
                        rerun_delay_s=settings.eval.sim.chat_rerun_delay_s,
                    )
                    transcripts.append(transcript)
    return transcripts


async def _run_chat(
    client: httpx.AsyncClient,
    graph_deps: GraphDeps,
    simulator: UserSimulator,
    scenario: Scenario,
    repeat_idx: int,
    order_service: OrderService,
    *,
    max_attempts: int,
    rerun_delay_s: float = 0.0,
) -> ConversationTranscript:
    """One chat; a dependency error voids it and it starts again, a task failure never does.

    A dropped connection on the simulated customer's side, after its own retries, voids the
    chat the same way; on the last attempt it is raised, so the run stops with no report.
    """
    discarded: list[str] = []
    while True:
        last = len(discarded) + 1 >= max_attempts
        try:
            transcript = await run_scenario_over_api(
                client, graph_deps, simulator, scenario, repeat_index=repeat_idx
            )
        except Exception as exc:
            if last or not is_retryable(exc):
                raise
            error = f"simulator:{type(exc).__name__}"
        else:
            error = transcript_error(transcript)
            if error is None or last:
                drop_refund_requests(order_service, refund_request_ids(order_service))
                return transcript.model_copy(update={"discarded_attempts": discarded})
        drop_refund_requests(order_service, refund_request_ids(order_service))
        logger.warning("Chat %s/%s voided by %s; running it again", scenario.id, repeat_idx, error)
        discarded.append(error)
        # An outage tends to last longer than one chat's quick retries, so wait it out.
        await asyncio.sleep(rerun_delay_s)


def _select_scenarios(
    scenarios: list[Scenario], *, split: str, subset: str, limit: int | None
) -> list[Scenario]:
    chosen = [s for s in scenarios if split == "all" or s.split == split]
    if subset == "nightly":
        chosen = [s for s in chosen if s.nightly]
    if limit is not None:
        chosen = chosen[:limit]
    if not chosen:
        raise ValueError("No scenarios matched the requested split/subset")
    return chosen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run multi-turn simulated support evaluations.")
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS)
    parser.add_argument("--split", choices=["dev", "test", "all"], default="test")
    parser.add_argument("--subset", choices=["all", "nightly"], default="all")
    parser.add_argument("--repeats", type=int, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--validity-report", type=Path, default=DEFAULT_VALIDITY)
    parser.add_argument("--run-root", type=Path, default=DEFAULT_RUN_ROOT)
    args = parser.parse_args(argv)

    settings = get_settings().model_copy(deep=True)
    # Allow high request volume during local/ASGI simulation runs.
    settings.api.rate_limit.per_customer = 10000
    settings.api.rate_limit.per_ip = 10000

    entry = load_registry().get("scenarios_v1")
    dataset_version = entry.version if entry is not None else "v1"
    if (
        entry is not None
        and args.scenarios.resolve() == (REPO_ROOT / entry.path).resolve()
        and file_hash(args.scenarios) != entry.sha256
    ):
        raise ValueError("scenarios_v1.jsonl hash does not match eval/registry.yaml")

    scenarios = _select_scenarios(
        load_scenarios(args.scenarios), split=args.split, subset=args.subset, limit=args.limit
    )
    repeats = args.repeats if args.repeats is not None else settings.eval.sim.repeats
    sim_model, sim_name = build_simulator_model(settings)
    simulator = UserSimulator(sim_model, model_name=sim_name, retry=settings.eval.sim.retry)

    order_service = OrderService(platform=settings)
    graph_deps = GraphDeps(settings=settings, order_service=order_service)
    try:
        transcripts = asyncio.run(
            run_suite(
                settings,
                scenarios,
                simulator=simulator,
                graph_deps=graph_deps,
                order_service=order_service,
                repeats=repeats,
            )
        )
    finally:
        order_service.close()

    by_id = {s.id: s for s in scenarios}
    evaluations = [
        evaluate_transcript(
            by_id[tr.scenario_id],
            tr,
            loop_threshold=settings.eval.sim.loop_threshold,
        )
        for tr in transcripts
    ]
    agg = aggregate_evaluations(
        evaluations,
        n_resamples=settings.eval.stats.n_resamples,
        seed=settings.eval.sim.seed,
        alpha=settings.eval.stats.alpha,
    )

    run_dir = args.run_root / f"sim-{args.split}-{datetime.now(UTC):%Y%m%d}-{uuid4().hex[:8]}"
    run_dir.mkdir(parents=True, exist_ok=True)
    write_text(
        run_dir / "items.jsonl",
        "\n".join(tr.model_dump_json() for tr in transcripts) + "\n",
    )
    if broken := invalid_transcripts_message(transcripts):
        sys.stderr.write(f"Invalid run, nothing reported: {broken}\nRows kept in {run_dir}\n")
        return INVALID_RUN_STATUS
    write_text(run_dir / "metrics.json", json.dumps(agg, indent=2) + "\n")

    write_text(
        args.report,
        render_sim_report(
            settings,
            agg,
            dataset_version=dataset_version,
            split=args.split,
            subset=args.subset,
            repeats=repeats,
            simulator_model=sim_name,
            discarded=[tr.discarded_attempts for tr in transcripts],
        ),
    )
    write_text(
        args.validity_report,
        render_validity_template(
            transcripts,
            sample_size=settings.eval.sim.validity_sample_size,
            run_dir=run_dir,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
