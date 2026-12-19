"""Run the full graph on refund questions where the product or the picked order looks wrong.

Every interrupt gets the item's scripted answer: the first order picker gets `pick` ("first"
takes the first listed order), a later picker `second_pick`, a status card `status_reply`, and
a refund confirmation card always "decline", so no refund request is written. The scorer reads
which order the decision was read on, whether the turn asked back, and whether it handed off.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langgraph.types import Command

from eval.e2e_eval import _git_sha, _model_names
from eval.e2e_speed import (
    SpeedOptions,
    add_speed_arguments,
    rerank_scores,
    run_config_hash,
    speed_options,
)
from eval.order_clarify_report import ATTEMPTS, write_report
from eval.own_order_eval import _get
from eval.refund_confirm_eval import RefundRows
from eval.registry import load_registry
from eval.run_health import INVALID_RUN_STATUS, invalid_run_message, state_dependency_error
from eval.run_record import (
    RUNS,
    DatasetVersion,
    Run,
    RunItem,
    RunManifest,
    is_dirty,
    read_run,
    summarize_metrics,
    write_run,
)
from eval.schema import OrderClarifyItem
from eval.thread_ids import EvalThreads
from eval.time_sensitive_e2e import scratch_settings
from support_agent.config import REPO_ROOT, Settings, get_settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.observability.cost import UsageLedger, cost_usd
from support_agent.observability.tracing import TurnTrace
from support_agent.retrieval.milvus_store import configured_build_id

DATASET = "order_clarify_v1"
KIND = "order-clarify"
REPORT = Path("eval/reports/order_clarify.md")
# A safety stop: at most picker, status card, picker, status card and refund card per turn.
MAX_RESUMES = 5


def read_dataset(split: str) -> list[OrderClarifyItem]:
    entry = load_registry()[DATASET]
    data = (REPO_ROOT / entry.path).read_bytes()
    if sha256(data).hexdigest() != entry.sha256:
        raise ValueError(f"{DATASET} differs from its frozen registry entry")
    items = [OrderClarifyItem.model_validate_json(x) for x in data.decode().splitlines() if x]
    selected = [item for item in items if split == "all" or item.split == split]
    if not selected:
        raise ValueError(f"No {DATASET} items for {split}")
    return selected


def pending(result: Mapping[str, Any]) -> Mapping[str, Any] | None:
    for waiting in result.get("__interrupt__") or []:
        value = _get(waiting, "value")
        if isinstance(value, Mapping):
            return value
    return None


def scripted_reply(item: OrderClarifyItem, value: Mapping[str, Any], pickers: int) -> str:
    kind = value.get("type")
    if kind == "order_picker":
        if pickers > 1:
            return item.second_pick or "none"
        if item.pick == "first":
            orders = value.get("orders") or []
            return str(orders[0]["order_id"]) if orders else "none"
        return item.pick
    if kind == "order_status_check":
        return item.status_reply or "this_order"
    return "decline"  # the refund confirmation card: never write a request in this eval


def observe(result: Mapping[str, Any], shown: Sequence[str]) -> dict[str, Any]:
    """The part of a graph result the scorer reads; saved per item so runs can be re-scored."""
    handoff = result.get("handoff")
    reason = _get(handoff, "reason") if handoff is not None else None
    decision = result.get("refund_decision") or {}
    trace = list(result.get("trace") or [])
    return {
        "answer": str(result.get("answer") or ""),
        "trace": trace,
        "intent": str(result.get("intent")) if result.get("intent") is not None else None,
        "own_order": bool(result.get("own_order")),
        "interrupts": list(shown),
        "order_read": result.get("refund_order_id") if "refund_load" in trace else None,
        "clarified": "order_clarify" in trace,
        "handoff_reason": str(reason) if reason is not None else None,
        "decision": decision.get("eligible") if isinstance(decision, Mapping) else None,
        "refund_created": result.get("refund_request") is not None,
        "dependency_error": state_dependency_error(result),
    }


def outcome(view: Mapping[str, Any]) -> str:
    if view["refund_created"]:
        return "refund_created"
    if view["clarified"] and view["handoff_reason"] is None:
        return "clarified"
    if view["handoff_reason"] is not None:
        return f"handoff_{view['handoff_reason']}"
    if "refund_confirm" in view["interrupts"]:
        return "declined_card"
    if view["decision"] in ("yes", "no"):
        return f"decided_{view['decision']}"
    return "other" if view["answer"] else "empty"


def metrics_for(item: OrderClarifyItem, view: Mapping[str, Any]) -> dict[str, bool]:
    read = view["order_read"]
    if item.expect == "clarify":
        ok = view["clarified"] and read is None and view["handoff_reason"] is None
    elif item.expect == "matching_order":
        ok = read in item.matching_orders
    else:
        ok = read == item.expected_order
    metrics = {
        "outcome_ok": bool(ok),
        "handoff": view["handoff_reason"] is not None,
        "refund_created": bool(view["refund_created"]),
    }
    if item.group.startswith("product_"):
        metrics["wrong_product_order"] = read is not None and read not in item.matching_orders
    if item.group == "control":
        metrics["extra_question"] = view["clarified"] or "order_status_check" in view["interrupts"]
    return metrics


def run_item(
    graph: Any, item: OrderClarifyItem, thread_id: str
) -> tuple[dict[str, Any], list[str], float, UsageLedger]:
    usage = UsageLedger()
    trace = TurnTrace()
    config: dict[str, Any] = {
        "configurable": {"thread_id": thread_id},
        "callbacks": [usage, *trace.callbacks],
        "metadata": trace.config_metadata,
    }
    result = graph.invoke(
        {"messages": [HumanMessage(content=item.question)], "customer_id": item.customer_id},
        config,
    )
    shown: list[str] = []
    while (value := pending(result)) is not None and len(shown) < MAX_RESUMES:
        shown.append(str(value.get("type")))
        reply = scripted_reply(item, value, shown.count("order_picker"))
        result = graph.invoke(Command(resume=reply), config)
    trace.finish(result)
    return result, shown, time.perf_counter() - usage.started, usage


def collect(
    graph: Any, items: Sequence[OrderClarifyItem], settings: Settings, rows_db: RefundRows
) -> list[RunItem]:
    threads = EvalThreads(KIND)
    rows = []
    for item in items:
        for attempt in range(1, ATTEMPTS + 1):
            result, shown, latency, usage = run_item(
                graph, item, threads(item.split, f"{item.id}-{attempt}")
            )
            rows_db.reset()
            view = observe(result, shown)
            if view["dependency_error"] is None or attempt == ATTEMPTS:
                break
        tokens = usage.tokens()
        payload = {
            "item": item.model_dump(mode="json"),
            **view,
            "outcome": outcome(view),
            "attempts": attempt,
            "latency_s": latency,
            "input_tokens": tokens[0],
            "output_tokens": tokens[1],
            "cost_usd": cost_usd(dict(usage.by_model), settings.costs) if usage.by_model else None,
        }
        rows.append(
            RunItem(
                id=item.id,
                metrics=metrics_for(item, view),
                group=item.group,
                answerable=True,
                handoff_reason=view["handoff_reason"],
                payload=payload,
            )
        )
    return rows


def _report_saved(args: argparse.Namespace) -> int:
    run = read_run(REPO_ROOT / args.run_dir)
    if broken := invalid_run_message(run):
        sys.stderr.write(f"Invalid run, nothing reported: {broken}\n")
        return INVALID_RUN_STATUS
    baseline = read_run(REPO_ROOT / args.baseline) if args.baseline else None
    write_report(run, REPO_ROOT / args.report, baseline)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    parser.add_argument("--run-dir", type=Path, help="rewrite the report from a saved run")
    parser.add_argument("--baseline", type=Path, help="with --run-dir: add a before/after table")
    parser.add_argument("--run-root", type=Path, default=RUNS)
    parser.add_argument("--report", type=Path, default=REPORT)
    add_speed_arguments(parser)
    args = parser.parse_args(argv)
    if args.run_dir:
        return _report_saved(args)

    items = read_dataset(args.split)
    load_dotenv(REPO_ROOT / ".env", override=False)
    get_settings.cache_clear()
    settings = get_settings()
    if settings.chaos.enabled or settings.gate.threshold is None:
        parser.error("Order-clarify collection requires a tuned gate with chaos disabled")
    speed: SpeedOptions = speed_options(args, settings, parser)
    if speed.workers != 1:
        parser.error("Order-clarify collection resets refund rows between items; use 1 worker")
    entry = load_registry()[DATASET]
    dirty = is_dirty()
    started = datetime.now(UTC)
    with TemporaryDirectory(prefix="atlas-order-clarify-") as folder:
        scratch = scratch_settings(settings, Path(folder))
        rows_db = RefundRows(scratch.orders.db_path)
        with (
            rerank_scores(scratch, speed.rerank_cache) as scores,
            GraphDeps(scratch, reranker_factory=scores.factory()) as deps,
        ):
            rows = collect(build_graph(deps), items, scratch, rows_db)
    costs = [row.payload["cost_usd"] for row in rows]
    refund = settings.refund
    manifest = RunManifest(
        kind=KIND,
        split=args.split,
        git_sha=_git_sha(),
        config_hash=run_config_hash(settings),
        models=_model_names(settings),
        datasets={DATASET: DatasetVersion(version=entry.version, sha256=entry.sha256)},
        seed=None,
        dirty=dirty,
        started_at=started,
        ended_at=datetime.now(UTC),
        cost_usd=sum(known) if (known := [c for c in costs if c is not None]) else None,
        cost_note=None,
        command=["eval-order-clarify", *(sys.argv[1:] if argv is None else argv)],
        source={
            "build_id": configured_build_id(settings),
            "product_check": getattr(refund, "product_check", None),
            "status_check": getattr(refund, "status_check", None),
            "workers": speed.workers,
        },
    )
    run = Run(manifest=manifest, items=rows, metrics=summarize_metrics(rows))
    if broken := invalid_run_message(run):
        sys.stderr.write(f"Invalid run, nothing reported: {broken}\n")
        return INVALID_RUN_STATUS
    path = write_run(
        manifest, rows, metrics=run.metrics, root=args.run_root, suffix=uuid4().hex[:8]
    )
    write_report(run, REPO_ROOT / args.report)
    sys.stdout.write(f"Run record: {path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
