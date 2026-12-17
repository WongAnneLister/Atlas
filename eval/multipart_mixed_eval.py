"""Run the full graph on mixed operational + knowledge messages and score each part.

Each item has one operational request (order status, shipping, refund, return, complaint) and one
knowledge question. The scorer asks two things per item. Did the operational part run its own path?
Was the knowledge part answered with its gold source, or (no-answer) named in a handoff?
A knowledge part that is neither answered nor handed off is a silent drop.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv

from eval.e2e_eval import _git_sha, _model_names, _run_item
from eval.e2e_speed import (
    SpeedOptions,
    add_speed_arguments,
    rerank_scores,
    run_config_hash,
    run_items,
    speed_options,
)
from eval.multipart_mixed_report import ATTEMPTS, write_report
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
from eval.schema import MixedItem
from eval.thread_ids import EvalThreads
from eval.time_sensitive_e2e import scratch_settings
from support_agent.config import REPO_ROOT, Settings, get_settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.graph.handoff import HandoffReason
from support_agent.graph.intents import INTENT_TO_PATH, Intent
from support_agent.graph.intents import Path as RoutePath
from support_agent.observability.cost import cost_usd
from support_agent.observability.tracing import TurnTrace
from support_agent.retrieval.milvus_store import configured_build_id

DATASET = "multipart_mixed_v1"
KIND = "multipart-mixed"
REPORT = Path("eval/reports/multipart_mixed.md")
# Handoffs raised by the knowledge path for the whole message: the customer's full question goes
# to a human, so its knowledge part is handed off by name.
KNOWLEDGE_REASONS = frozenset(
    {
        HandoffReason.LOW_EVIDENCE,
        HandoffReason.LOW_GROUNDING,
        HandoffReason.INCOMPLETE_EVIDENCE,
        HandoffReason.INVALID_ANSWER,
        HandoffReason.ANSWER_ERROR,
        HandoffReason.RETRIEVAL_ERROR,
        HandoffReason.DEPENDENCY_UNAVAILABLE,
        HandoffReason.CONTEXT_OVERFLOW,
    }
)


def read_dataset(split: str) -> list[MixedItem]:
    entry = load_registry()[DATASET]
    data = (REPO_ROOT / entry.path).read_bytes()
    if sha256(data).hexdigest() != entry.sha256:
        raise ValueError(f"{DATASET} differs from its frozen registry entry")
    items = [MixedItem.model_validate_json(line) for line in data.decode().splitlines() if line]
    selected = [item for item in items if split == "all" or item.split == split]
    if not selected:
        raise ValueError(f"No {DATASET} items for {split}")
    return selected


def _get(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def _is_knowledge(part: Mapping[str, Any]) -> bool:
    try:
        intent = Intent(str(part.get("intent")))
    except ValueError:
        return False
    return INTENT_TO_PATH[intent] == RoutePath.KNOWLEDGE


def _part_view(part: Any) -> dict[str, Any]:
    intent = _get(part, "intent")
    return {
        "text": _get(part, "text"),
        "intent": str(intent) if intent is not None else None,
        "answered": bool(_get(part, "answered")),
        "handed_off": bool(_get(part, "handed_off")),
        "cited_section_ids": list(_get(part, "cited_section_ids") or []),
    }


def observe(result: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a graph result the scorer reads; saved per item so runs can be re-scored."""
    handoff = result.get("handoff")
    reason = _get(handoff, "reason") if handoff is not None else None
    return {
        "answer": str(result.get("answer") or ""),
        "trace": list(result.get("trace") or []),
        "handoff_reason": str(reason) if reason is not None else None,
        "handoff_message": _get(handoff, "customer_message") if handoff is not None else None,
        "handoff_parts": [_part_view(part) for part in (_get(handoff, "parts") or [])],
        "cited_section_ids": [
            str(_get(citation, "section_id")) for citation in result.get("citations") or []
        ],
        "parts": [_part_view(part) for part in (result.get("parts") or [])],
        "dependency_error": state_dependency_error(result),
    }


def knowledge_citations(view: Mapping[str, Any]) -> list[str]:
    """Sections cited for the knowledge question, not for the order or refund reply.

    A refund decision cites the return policy too; that citation answers the refund, not the
    customer's other question. The part route records each part's own citations. Without it, only
    a whole-message knowledge answer (the `answer` node) cites for the question.
    """
    parts = [part for part in view.get("parts") or [] if _is_knowledge(part)]
    if any(part["answered"] or part["handed_off"] for part in parts):
        return [
            section
            for part in parts
            if part["answered"]
            for section in part.get("cited_section_ids") or []
        ]
    return list(view["cited_section_ids"]) if "answer" in view["trace"] else []


def op_handled(item: MixedItem, view: Mapping[str, Any]) -> bool:
    trace = view["trace"]
    intent = item.operational.intent
    if intent in ("order_status", "shipping_delivery"):
        return "tools" in trace and item.operational.order_id in view["answer"]
    if intent in ("refund_request", "return_exchange"):
        return "refund_load" in trace
    return "complaint" in trace and view["handoff_reason"] is not None


def metrics_for(item: MixedItem, view: Mapping[str, Any]) -> dict[str, bool]:
    cited = knowledge_citations(view)
    listed = view["handoff_reason"] in KNOWLEDGE_REASONS or any(
        part["handed_off"] and _is_knowledge(part) for part in view.get("handoff_parts") or []
    )
    answered_gold = bool(set(item.knowledge.gold_sections) & set(cited))
    knowledge_correct = answered_gold if item.knowledge.answerable else listed and not cited
    operational = op_handled(item, view)
    metrics: dict[str, bool] = {
        "op_handled": operational,
        "kn_correct": knowledge_correct,
        "item_success": operational and knowledge_correct,
        "kn_silent_drop": not cited and not listed,
    }
    if item.knowledge.answerable:
        metrics["kn_answered_gold"] = answered_gold
    else:
        metrics["kn_false_accept"] = bool(cited)
    return metrics


def score(item: MixedItem, result: Mapping[str, Any]) -> tuple[dict[str, bool], dict[str, Any]]:
    view = observe(result)
    return metrics_for(item, view), {"item": item.model_dump(mode="json"), **view}


def rescore(run: Run, source: Path) -> Run:
    """Apply the current scorer to a saved run's observations; the graph is not re-run."""
    rows = []
    for row in run.items:
        view = {"handoff_parts": [], **row.payload}
        item = MixedItem.model_validate(view["item"])
        rows.append(row.model_copy(update={"metrics": metrics_for(item, view)}))
    manifest = run.manifest.model_copy(
        update={
            "command": [*run.manifest.command, "--rescore"],
            "source": {**run.manifest.source, "rescored_from": str(source)},
        }
    )
    return Run(manifest=manifest, items=rows, metrics=summarize_metrics(rows))


def collect(
    graph: Any, items: Sequence[MixedItem], settings: Settings, *, workers: int
) -> list[RunItem]:
    threads = EvalThreads("multipart-mixed")
    done: dict[str, RunItem] = {}

    def run(item: MixedItem) -> RunItem:
        for attempt in range(1, ATTEMPTS + 1):
            result, latency, usage = _run_item(
                graph,
                item,
                settings.evaluation.customer_id,
                threads(item.split, f"{item.id}-{attempt}"),
                TurnTrace(),
            )
            metrics, payload = score(item, result)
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
            group=f"{item.group}:{'answerable' if item.knowledge.answerable else 'no_answer'}",
            answerable=item.knowledge.answerable,
            handoff_reason=payload["handoff_reason"],
            payload=payload,
        )

    run_items(items, run, workers=workers, done=lambda item, row: done.__setitem__(item.id, row))
    return [done[item.id] for item in items]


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

    items = read_dataset(args.split)
    load_dotenv(REPO_ROOT / ".env", override=False)
    get_settings.cache_clear()
    settings = get_settings()
    if settings.chaos.enabled or settings.gate.threshold is None:
        parser.error("Mixed collection requires a tuned gate with chaos disabled")
    speed: SpeedOptions = speed_options(args, settings, parser)
    entry = load_registry()[DATASET]
    dirty = is_dirty()
    started = datetime.now(UTC)
    with TemporaryDirectory(prefix="atlas-mixed-") as folder:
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
        command=["eval-multipart-mixed", *(sys.argv[1:] if argv is None else argv)],
        source={
            "build_id": configured_build_id(settings),
            "operational_parts": getattr(settings.planning, "operational_parts", None),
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
