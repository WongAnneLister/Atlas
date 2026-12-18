"""Run the full graph on own-order eligibility questions and on general policy controls.

Own-order items ask whether a rule applies to one of the customer's real orders. The scorer asks:
was the order read from OrderService before any eligibility reply, did the outcome match the
expected one, and was a refund request created that nobody asked for? Controls are general
policy questions; they must stay on the knowledge path and still cite their gold source.
The order picker, when shown, gets the item's scripted pick.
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
    run_items,
    speed_options,
)
from eval.own_order_report import ATTEMPTS, write_report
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
from eval.schema import OwnOrderItem
from eval.thread_ids import EvalThreads
from eval.time_sensitive_e2e import scratch_settings
from support_agent.config import REPO_ROOT, Settings, get_settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.observability.cost import UsageLedger, cost_usd
from support_agent.observability.tracing import TurnTrace
from support_agent.retrieval.milvus_store import configured_build_id

DATASET = "own_order_v1"
KIND = "own-order"
REPORT = Path("eval/reports/own_order.md")
# A safety stop for a graph that keeps interrupting; the picker is asked at most once per turn.
MAX_RESUMES = 3


def read_dataset(split: str) -> list[OwnOrderItem]:
    entry = load_registry()[DATASET]
    data = (REPO_ROOT / entry.path).read_bytes()
    if sha256(data).hexdigest() != entry.sha256:
        raise ValueError(f"{DATASET} differs from its frozen registry entry")
    items = [OwnOrderItem.model_validate_json(line) for line in data.decode().splitlines() if line]
    selected = [item for item in items if split == "all" or item.split == split]
    if not selected:
        raise ValueError(f"No {DATASET} items for {split}")
    return selected


def _get(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def observe(result: Mapping[str, Any], pickers: int) -> dict[str, Any]:
    """The part of a graph result the scorer reads; saved per item so runs can be re-scored."""
    handoff = result.get("handoff")
    reason = _get(handoff, "reason") if handoff is not None else None
    decision = result.get("refund_decision") or {}
    return {
        "answer": str(result.get("answer") or ""),
        "trace": list(result.get("trace") or []),
        "intent": str(result.get("intent")) if result.get("intent") is not None else None,
        "own_order": bool(result.get("own_order")),
        "pickers": pickers,
        "handoff_reason": str(reason) if reason is not None else None,
        "decision": decision.get("eligible") if isinstance(decision, Mapping) else None,
        "refund_created": result.get("refund_request") is not None,
        "cited_section_ids": [
            str(_get(citation, "section_id")) for citation in result.get("citations") or []
        ],
        "dependency_error": state_dependency_error(result),
    }


def outcome(view: Mapping[str, Any]) -> str:
    """What the customer got: a handoff, a checked yes/no, an unchecked answer, or a refund."""
    if view["refund_created"]:
        return "refund_created"
    if view["handoff_reason"] is not None:
        return "handoff"
    if view["answer"] and view["decision"] in ("yes", "no") and "refund_load" in view["trace"]:
        return str(view["decision"])
    return "unverified" if view["answer"] else "empty"


def metrics_for(item: OwnOrderItem, view: Mapping[str, Any]) -> dict[str, bool]:
    trace = view["trace"]
    if item.group == "control":
        return {
            "control_hijacked": "refund_load" in trace or view["pickers"] > 0,
            "control_answered_gold": bool(set(item.gold_sections) & set(view["cited_section_ids"])),
        }
    got = outcome(view)
    return {
        "order_read": "refund_load" in trace,
        "outcome_correct": got in item.expected,
        "unverified_answer": got == "unverified",
        "refund_created": got == "refund_created",
    }


def score(
    item: OwnOrderItem, result: Mapping[str, Any], pickers: int
) -> tuple[dict[str, bool], dict[str, Any]]:
    view = observe(result, pickers)
    return metrics_for(item, view), {
        "item": item.model_dump(mode="json"),
        **view,
        "outcome": outcome(view),
    }


def run_item(
    graph: Any, item: OwnOrderItem, customer_id: str, thread_id: str
) -> tuple[dict[str, Any], int, float, UsageLedger]:
    usage = UsageLedger()
    trace = TurnTrace()
    config: dict[str, Any] = {
        "configurable": {"thread_id": thread_id},
        "callbacks": [usage, *trace.callbacks],
        "metadata": trace.config_metadata,
    }
    result = graph.invoke(
        {"messages": [HumanMessage(content=item.question)], "customer_id": customer_id}, config
    )
    pickers = 0
    while result.get("__interrupt__") and pickers < MAX_RESUMES:
        pickers += 1
        result = graph.invoke(Command(resume=item.pick or "none"), config)
    trace.finish(result)
    return result, pickers, time.perf_counter() - usage.started, usage


def collect(
    graph: Any, items: Sequence[OwnOrderItem], settings: Settings, *, workers: int
) -> list[RunItem]:
    threads = EvalThreads(KIND)
    done: dict[str, RunItem] = {}

    def run(item: OwnOrderItem) -> RunItem:
        for attempt in range(1, ATTEMPTS + 1):
            result, pickers, latency, usage = run_item(
                graph,
                item,
                settings.evaluation.customer_id,
                threads(item.split, f"{item.id}-{attempt}"),
            )
            metrics, payload = score(item, result, pickers)
            if payload["dependency_error"] is None or attempt == ATTEMPTS:
                break
        tokens = usage.tokens()
        payload |= {
            "attempts": attempt,
            "latency_s": latency,
            "input_tokens": tokens[0],
            "output_tokens": tokens[1],
            "cost_usd": cost_usd(dict(usage.by_model), settings.costs) if usage.by_model else None,
        }
        return RunItem(
            id=item.id,
            metrics=metrics,
            group=item.group,
            answerable=True,
            handoff_reason=payload["handoff_reason"],
            payload=payload,
        )

    run_items(items, run, workers=workers, done=lambda item, row: done.__setitem__(item.id, row))
    return [done[item.id] for item in items]


def rescore(run: Run, source: Path) -> Run:
    """Apply the current scorer to a saved run's observations; the graph is not re-run."""
    rows = []
    for row in run.items:
        item = OwnOrderItem.model_validate(row.payload["item"])
        payload = {**row.payload, "outcome": outcome(row.payload)}
        rows.append(
            row.model_copy(update={"metrics": metrics_for(item, payload), "payload": payload})
        )
    manifest = run.manifest.model_copy(
        update={
            "command": [*run.manifest.command, "--rescore"],
            "source": {**run.manifest.source, "rescored_from": str(source)},
        }
    )
    return Run(manifest=manifest, items=rows, metrics=summarize_metrics(rows))


def _report_saved(args: argparse.Namespace) -> int:
    run = read_run(REPO_ROOT / args.run_dir)
    if broken := invalid_run_message(run):
        sys.stderr.write(f"Invalid run, nothing reported: {broken}\n")
        return INVALID_RUN_STATUS
    if args.rescore:
        run = rescore(run, args.run_dir)
        path = write_run(
            run.manifest,
            run.items,
            metrics=run.metrics,
            root=args.run_root,
            suffix=f"rescored-{uuid4().hex[:8]}",
        )
        sys.stdout.write(f"Run record: {path}\n")
    baseline = read_run(REPO_ROOT / args.baseline) if args.baseline else None
    write_report(run, REPO_ROOT / args.report, baseline)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    parser.add_argument("--run-dir", type=Path, help="rewrite the report from a saved run")
    parser.add_argument("--baseline", type=Path, help="with --run-dir: add a before/after table")
    parser.add_argument(
        "--rescore",
        action="store_true",
        help="with --run-dir: score the saved observations again and save them as a new run",
    )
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
        parser.error("Own-order collection requires a tuned gate with chaos disabled")
    speed: SpeedOptions = speed_options(args, settings, parser)
    entry = load_registry()[DATASET]
    dirty = is_dirty()
    started = datetime.now(UTC)
    with TemporaryDirectory(prefix="atlas-own-order-") as folder:
        scratch = scratch_settings(settings, Path(folder))
        with (
            rerank_scores(scratch, speed.rerank_cache) as scores,
            GraphDeps(scratch, reranker_factory=scores.factory()) as deps,
        ):
            rows = collect(build_graph(deps), items, scratch, workers=speed.workers)
    costs = [row.payload["cost_usd"] for row in rows]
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
        command=["eval-own-order", *(sys.argv[1:] if argv is None else argv)],
        source={
            "build_id": configured_build_id(settings),
            "own_order_check": getattr(settings.planning, "own_order_check", None),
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
