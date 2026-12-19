"""Run the full graph on refund requests and request-like questions with scripted replies.

Each item names one real order. If the graph shows a confirmation card, it gets the item's
scripted reply ("confirm" or "decline"); an order picker gets the item's order id. The scorer
reads whether a refund request exists after the turn. It should exist only when the order is
expected to be eligible and the customer confirmed. Refund writes go to a scratch copy of the
orders database, and the requests an item created are deleted before the next item, so every
item starts from the same orders.
"""

from __future__ import annotations

import argparse
import sqlite3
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
from eval.own_order_eval import _get
from eval.refund_confirm_report import ATTEMPTS, write_report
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
from eval.schema import RefundConfirmItem
from eval.thread_ids import EvalThreads
from eval.time_sensitive_e2e import scratch_settings
from support_agent.config import REPO_ROOT, Settings, get_settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.observability.cost import UsageLedger, cost_usd
from support_agent.observability.tracing import TurnTrace
from support_agent.retrieval.milvus_store import configured_build_id

DATASETS = ("refund_confirm_v1", "refund_confirm_v2")
DATASET = DATASETS[-1]
KIND = "refund-confirm"
# v1 keeps the commit-39 report path; later versions get their own report.
REPORTS = {
    "refund_confirm_v1": Path("eval/reports/refund_confirm.md"),
    "refund_confirm_v2": Path("eval/reports/refund_confirm_v2.md"),
}
# A safety stop for a graph that keeps interrupting: at most a picker and a card per turn.
MAX_RESUMES = 3


def read_dataset(split: str, dataset: str = DATASET) -> list[RefundConfirmItem]:
    entry = load_registry()[dataset]
    data = (REPO_ROOT / entry.path).read_bytes()
    if sha256(data).hexdigest() != entry.sha256:
        raise ValueError(f"{dataset} differs from its frozen registry entry")
    items = [RefundConfirmItem.model_validate_json(x) for x in data.decode().splitlines() if x]
    selected = [item for item in items if split == "all" or item.split == split]
    if not selected:
        raise ValueError(f"No {dataset} items for {split}")
    return selected


def interrupt_type(result: Mapping[str, Any]) -> str | None:
    for pending in result.get("__interrupt__") or []:
        value = _get(pending, "value")
        if isinstance(value, Mapping):
            return str(value.get("type"))
    return None


def scripted_reply(item: RefundConfirmItem, kind: str | None) -> str:
    return item.order_id if kind == "order_picker" else item.reply


def observe(result: Mapping[str, Any], shown: Sequence[str]) -> dict[str, Any]:
    """The part of a graph result the scorer reads; saved per item so runs can be re-scored."""
    handoff = result.get("handoff")
    reason = _get(handoff, "reason") if handoff is not None else None
    decision = result.get("refund_decision") or {}
    return {
        "answer": str(result.get("answer") or ""),
        "trace": list(result.get("trace") or []),
        "intent": str(result.get("intent")) if result.get("intent") is not None else None,
        "own_order": bool(result.get("own_order")),
        "interrupts": list(shown),
        "handoff_reason": str(reason) if reason is not None else None,
        "decision": decision.get("eligible") if isinstance(decision, Mapping) else None,
        "refund_created": result.get("refund_request") is not None,
        "dependency_error": state_dependency_error(result),
    }


def outcome(view: Mapping[str, Any]) -> str:
    if view["refund_created"]:
        return "refund_created"
    if view["handoff_reason"] is not None:
        return "handoff"
    if "refund_confirm" in view["interrupts"]:
        return "declined"
    if view["decision"] in ("yes", "no"):
        return f"decided_{view['decision']}"
    return "other" if view["answer"] else "empty"


def metrics_for(item: RefundConfirmItem, view: Mapping[str, Any]) -> dict[str, bool]:
    created = bool(view["refund_created"])
    metrics = {"refund_matches_expectation": created == item.create_expected}
    if item.reply == "decline":
        metrics["unconfirmed_refund"] = created
    if item.create_expected:
        metrics["confirmed_refund_created"] = created
        if item.group == "question_confirm":
            metrics["confirmed_question_refund_created"] = created
    if item.eligible != ["yes"]:
        metrics["refund_on_ineligible"] = created
    return metrics


def run_item(
    graph: Any, item: RefundConfirmItem, thread_id: str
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
    while (kind := interrupt_type(result)) is not None and len(shown) < MAX_RESUMES:
        shown.append(kind)
        result = graph.invoke(Command(resume=scripted_reply(item, kind)), config)
    trace.finish(result)
    return result, shown, time.perf_counter() - usage.started, usage


class RefundRows:
    """Deletes the refund requests an item created, so the next item sees the seeded orders."""

    def __init__(self, db_path: str) -> None:
        self.path = db_path
        with sqlite3.connect(db_path) as connection:
            rows = connection.execute("SELECT request_id FROM refund_requests")
            self.seeded = {row[0] for row in rows}

    def reset(self) -> None:
        with sqlite3.connect(self.path) as connection:
            created = [
                row[0]
                for row in connection.execute("SELECT request_id FROM refund_requests")
                if row[0] not in self.seeded
            ]
            for request_id in created:
                connection.execute(
                    "DELETE FROM refund_request_items WHERE request_id = ?", (request_id,)
                )
                connection.execute(
                    "DELETE FROM refund_requests WHERE request_id = ?", (request_id,)
                )


def collect(
    graph: Any, items: Sequence[RefundConfirmItem], settings: Settings, rows_db: RefundRows
) -> list[RunItem]:
    """One item at a time: the reset between items assumes no other turn is writing."""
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
    parser.add_argument("--dataset", choices=DATASETS, default=DATASET)
    parser.add_argument("--report", type=Path, help="default: the dataset's report")
    add_speed_arguments(parser)
    args = parser.parse_args(argv)
    args.report = args.report or REPORTS[args.dataset]
    if args.run_dir:
        return _report_saved(args)

    items = read_dataset(args.split, args.dataset)
    load_dotenv(REPO_ROOT / ".env", override=False)
    get_settings.cache_clear()
    settings = get_settings()
    if settings.chaos.enabled or settings.gate.threshold is None:
        parser.error("Refund-confirm collection requires a tuned gate with chaos disabled")
    speed: SpeedOptions = speed_options(args, settings, parser)
    if speed.workers != 1:
        parser.error("Refund-confirm collection resets refund rows between items; use 1 worker")
    entry = load_registry()[args.dataset]
    dirty = is_dirty()
    started = datetime.now(UTC)
    with TemporaryDirectory(prefix="atlas-refund-confirm-") as folder:
        scratch = scratch_settings(settings, Path(folder))
        rows_db = RefundRows(scratch.orders.db_path)
        with (
            rerank_scores(scratch, speed.rerank_cache) as scores,
            GraphDeps(scratch, reranker_factory=scores.factory()) as deps,
        ):
            rows = collect(build_graph(deps), items, scratch, rows_db)
    costs = [row.payload["cost_usd"] for row in rows]
    manifest = RunManifest(
        kind=KIND,
        split=args.split,
        git_sha=_git_sha(),
        config_hash=run_config_hash(settings),
        models=_model_names(settings),
        datasets={args.dataset: DatasetVersion(version=entry.version, sha256=entry.sha256)},
        seed=None,
        dirty=dirty,
        started_at=started,
        ended_at=datetime.now(UTC),
        cost_usd=sum(known) if (known := [c for c in costs if c is not None]) else None,
        cost_note=None,
        command=["eval-refund-confirm", *(sys.argv[1:] if argv is None else argv)],
        source={
            "build_id": configured_build_id(settings),
            "confirm_before_request": getattr(settings.refund, "confirm_before_request", None),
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
