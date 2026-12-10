"""Send an eval set through a real MCP stdio session and score it like the e2e eval.

The server runs as a subprocess (`python -m support_agent.mcp_server`), exactly as an MCP
client such as Claude Desktop would start it. Acceptance uses `eval.metrics.accepted`, so
false-accept here means the same thing as in `make eval-smoke`.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters

from eval.common import load_items
from eval.e2e_eval import _model_names
from eval.e2e_speed import run_config_hash
from eval.metrics import accepted
from eval.run_record import (
    RunItem,
    RunManifest,
    dataset_version,
    format_summary,
    git,
    is_dirty,
    summarize_metrics,
    write_run,
)
from support_agent.config import REPO_ROOT, Settings, get_settings
from support_agent.data.doc_models import digest, write_text
from support_agent.mcp_server.__main__ import read_only_settings

KIND = "mcp"
logger = logging.getLogger(__name__)


def _item_metrics(answerable: bool, reply: dict[str, Any] | None, latency: float) -> dict[str, Any]:
    ok = reply is not None and accepted(
        reply["route"], reply["reply"], handoff=reply["status"] != "answered"
    )
    # A partial reply carries a handoff, so `accepted` is False, but it still states cited facts.
    partial = reply is not None and reply["status"] == "partial" and bool(reply["citations"])
    metrics: dict[str, Any] = {"pass_rate": ok, "tool_error": reply is None, "latency_s": latency}
    if answerable:
        metrics["false_reject"] = not ok
        metrics["partial_or_full_answer"] = ok or partial
    else:
        # Same rule as eval.metrics.noanswer_false_accept: any answered part is a false accept.
        metrics["false_accept"] = ok or partial
    return metrics


async def _collect(settings: Settings, items: list[Any], customer_id: str) -> list[RunItem]:
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "support_agent.mcp_server", "--customer-id", customer_id],
        env=dict(os.environ),
        cwd=str(REPO_ROOT),
    )
    rows: list[RunItem] = []
    async with Client(server, read_timeout_seconds=settings.mcp.eval_call_timeout_s) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        if tools != {"ask_support", "list_my_orders", "get_order_status"}:
            raise RuntimeError(f"Unexpected MCP tool list: {sorted(tools)}")
        for index, item in enumerate(items, start=1):
            started = time.perf_counter()
            result = await client.call_tool("ask_support", {"question": item.question})
            latency = time.perf_counter() - started
            reply = None if result.is_error else result.structured_content
            rows.append(
                RunItem(
                    id=item.id,
                    group=item.group,
                    answerable=item.answerable,
                    handoff_reason=(reply or {}).get("handoff_reason"),
                    metrics=_item_metrics(item.answerable, reply, latency),
                    payload={
                        "status": (reply or {}).get("status", "tool_error"),
                        "route": (reply or {}).get("route", []),
                        "citations": len((reply or {}).get("citations", [])),
                        "gate": (reply or {}).get("gate"),
                    },
                )
            )
            logger.info(
                "[%d/%d] %s -> %s", index, len(items), item.id[:40], rows[-1].payload["status"]
            )
    return rows


def _report(path: Path, manifest: RunManifest, run_dir: Path, rows: list[RunItem]) -> None:
    metrics = summarize_metrics(rows, {"latency_s": "p95"})
    statuses: dict[str, int] = {}
    for row in rows:
        statuses[row.payload["status"]] = statuses.get(row.payload["status"], 0) + 1
    lines = [
        "# MCP server eval (commit 36, 36b)",
        "",
        "Each question went through a real MCP stdio session to `ask_support`.",
        "Acceptance uses `eval.metrics.accepted`, the same rule as `make eval-smoke`.",
        "",
        f"- Run: `{run_dir.relative_to(REPO_ROOT)}`",
        f"- Git SHA: `{manifest.git_sha}` (dirty: {manifest.dirty})",
        f"- Config hash: `{manifest.config_hash}`",
        f"- Models: {', '.join(f'{k}={v}' for k, v in manifest.models.items())}",
        f"- Datasets: {', '.join(f'{k} {v.version}' for k, v in manifest.datasets.items())}",
        f"- Split: `{manifest.split}`; items: {len(rows)}",
        f"- Date: {manifest.ended_at:%Y-%m-%d %H:%M} UTC" if manifest.ended_at else "- Date: n/a",
        "",
        "| Metric | Value [95% CI] |",
        "|---|---|",
    ]
    names = ("false_accept", "false_reject", "partial_or_full_answer", "pass_rate", "tool_error")
    for name in names:
        if name in metrics.metrics:
            lines.append(f"| {name} | {format_summary(metrics.metrics[name])} |")
    if "latency_s" in metrics.metrics:
        latency = format_summary(metrics.metrics["latency_s"], rate=False)
        lines.append(f"| latency_p95_s | {latency} |")
    lines += ["", "| Reply status | Count |", "|---|---:|"]
    lines += [f"| {name} | {count} |" for name, count in sorted(statuses.items())]
    write_text(path, "\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-file", default="eval/sets/smoke.jsonl")
    parser.add_argument("--split", default="test")
    parser.add_argument("--report", default="eval/reports/mcp.md")
    parser.add_argument("--limit", type=int, default=None, help="first N items, for a quick check")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    settings = read_only_settings(get_settings())
    if settings.gate.threshold is None:
        raise RuntimeError("gate.threshold is unset; run `make sweep` first")
    eval_path = REPO_ROOT / args.eval_file
    items = [item for item in load_items(eval_path) if item.split == args.split]
    items = items[: args.limit] if args.limit else items
    if not items:
        raise ValueError("No eval items match the requested split")
    started = datetime.now(UTC)
    dirty = is_dirty()
    rows = asyncio.run(_collect(settings, items, settings.evaluation.customer_id))
    manifest = RunManifest(
        kind=KIND,
        split=args.split,
        git_sha=git("rev-parse", "HEAD"),
        config_hash=run_config_hash(settings),
        models=_model_names(settings),
        datasets=dataset_version(digest(eval_path.read_text(encoding="utf-8"))),
        seed=None,
        dirty=dirty,
        started_at=started,
        ended_at=datetime.now(UTC),
        cost_usd=None,
        cost_note="not metered through MCP; see make eval-smoke for per-call cost",
        command=[sys.executable, "-m", "eval.mcp_eval", *(argv or sys.argv[1:])],
        source={"eval_file": args.eval_file, "limit": args.limit},
    )
    suffix = f"limit{args.limit}" if args.limit else None
    run_dir = write_run(manifest, rows, suffix=suffix)
    _report(REPO_ROOT / args.report, manifest, run_dir, rows)
    logger.info("Wrote %s and %s", run_dir.relative_to(REPO_ROOT), args.report)


if __name__ == "__main__":
    main()
