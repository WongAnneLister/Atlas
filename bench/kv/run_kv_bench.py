"""Self-hosted GPU KV prefix-cache benchmark (llama.cpp llama-server or vLLM).

Measures real KV cache hit ratio, streaming TTFT, and server-side prompt-eval latency
across Atlas's four context strategies (sliding, rolling, chunked, chunked_nocache).
Skips cleanly when no GPU and no remote server URL are configured.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple
from uuid import uuid4

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.kv.workload import (  # noqa: E402
    OPT_ARMS,
    STRATEGIES,
    KVTurnPrompt,
    build_kv_workload,
    build_optimization_workload,
    build_shared_l0_warmup,
)
from support_agent.context.settings import ContextStrategy  # noqa: E402

logger = logging.getLogger(__name__)

_PROM_LINE_RE = re.compile(
    r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{[^}]*\})?\s+([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
)


class TurnMeasurement(NamedTuple):
    strategy: str
    conversation_id: str
    turn_index: int
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    ttft_ms: float
    total_latency_ms: float
    prompt_eval_ms: float | None
    compaction_events: int
    system_fingerprint: str | None
    node: str = "decide"


def has_nvidia_gpu() -> bool:
    return shutil.which("nvidia-smi") is not None


def detect_local_gpu() -> str | None:
    if not has_nvidia_gpu():
        return None
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader",
            ],
            text=True,
            timeout=5,
        ).strip()
        return out.splitlines()[0].strip() if out else None
    except Exception:
        return None


def _git_provenance() -> tuple[str, bool]:
    try:
        sha = subprocess.check_output(
            ["git", "-c", f"safe.directory={REPO_ROOT}", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            text=True,
        ).strip()
        status = subprocess.check_output(
            ["git", "-c", f"safe.directory={REPO_ROOT}", "status", "--porcelain"],
            cwd=REPO_ROOT,
            text=True,
        ).strip()
        return sha, bool(status)
    except Exception:
        return "unknown", False


def parse_prometheus_metrics(text: str) -> dict[str, float]:
    """Parse Prometheus exposition lines, summing labeled series by base metric name."""
    totals: dict[str, float] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _PROM_LINE_RE.match(line)
        if not match:
            continue
        name, val_str = match.group(1), match.group(2)
        try:
            totals[name] = totals.get(name, 0.0) + float(val_str)
        except ValueError:
            continue
    return totals


def _scrape_metrics(client: httpx.Client, endpoint: str) -> dict[str, float]:
    try:
        resp = client.get(f"{endpoint}/metrics")
        if resp.status_code != 200:
            return {}
        return parse_prometheus_metrics(resp.text)
    except Exception:
        return {}


def _detect_backend(metrics: dict[str, float], requested: str) -> str:
    if requested != "auto":
        return requested
    if any(k.startswith("llamacpp:") for k in metrics):
        return "llama.cpp"
    if any(k.startswith("vllm:") for k in metrics):
        return "vllm"
    return "openai-compatible"


def _compute_metrics_delta(
    before: dict[str, float], after: dict[str, float], backend: str
) -> dict[str, float]:
    if not before or not after:
        return {}
    if backend == "llama.cpp":
        # llamacpp:prompt_tokens_total excludes cached tokens; total prompt = processed + cached.
        processed = max(
            0.0,
            after.get("llamacpp:prompt_tokens_total", 0.0)
            - before.get("llamacpp:prompt_tokens_total", 0.0),
        )
        cached = max(
            0.0,
            after.get("llamacpp:prompt_tokens_cached_total", 0.0)
            - before.get("llamacpp:prompt_tokens_cached_total", 0.0),
        )
        prompt_s = max(
            0.0,
            after.get("llamacpp:prompt_seconds_total", 0.0)
            - before.get("llamacpp:prompt_seconds_total", 0.0),
        )
        predicted = max(
            0.0,
            after.get("llamacpp:tokens_predicted_total", 0.0)
            - before.get("llamacpp:tokens_predicted_total", 0.0),
        )
        return {
            "prompt_tokens_processed": processed,
            "prompt_tokens_cached": cached,
            "prompt_seconds": prompt_s,
            "predicted_tokens": predicted,
        }
    if backend == "vllm":
        hit_key = (
            "vllm:gpu_prefix_cache_hits_total"
            if "vllm:gpu_prefix_cache_hits_total" in after
            else "vllm:prefix_cache_hits_total"
        )
        qry_key = (
            "vllm:gpu_prefix_cache_queries_total"
            if "vllm:gpu_prefix_cache_queries_total" in after
            else "vllm:prefix_cache_queries_total"
        )
        hits = max(0.0, after.get(hit_key, 0.0) - before.get(hit_key, 0.0))
        queries = max(0.0, after.get(qry_key, 0.0) - before.get(qry_key, 0.0))
        return {
            "prompt_tokens_processed": max(0.0, queries - hits),
            "prompt_tokens_cached": hits,
            "prompt_seconds": 0.0,
            "predicted_tokens": 0.0,
        }
    return {}


def _merge_deltas(deltas: list[dict[str, float]]) -> dict[str, float]:
    valid = [d for d in deltas if d]
    if not valid:
        return {}
    merged: dict[str, float] = {}
    for key in (
        "prompt_tokens_processed",
        "prompt_tokens_cached",
        "prompt_seconds",
        "predicted_tokens",
    ):
        merged[key] = sum(d.get(key, 0.0) for d in valid)
    total = merged["prompt_tokens_processed"] + merged["prompt_tokens_cached"]
    merged["total_prompt_tokens"] = total
    merged["kv_cache_hit_ratio"] = (merged["prompt_tokens_cached"] / total) if total > 0 else 0.0
    return merged


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round(pct * (len(ordered) - 1))))
    return ordered[idx]


def _flush_slot(
    client: httpx.Client,
    endpoint: str,
    *,
    model: str,
    id_slot: int,
    backend: str,
    nonce: str,
) -> None:
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": f"__kv_flush_{nonce}__"}],
        "max_tokens": 1,
        "temperature": 0.0,
    }
    if backend == "llama.cpp":
        body["cache_prompt"] = True
        body["id_slot"] = id_slot
    resp = client.post(f"{endpoint}/v1/chat/completions", json=body)
    resp.raise_for_status()


def _stream_turn(
    client: httpx.Client,
    endpoint: str,
    *,
    model: str,
    turn: KVTurnPrompt,
    max_tokens: int,
    cache_prompt: bool,
    id_slot: int,
    backend: str,
) -> TurnMeasurement:
    body: dict[str, Any] = {
        "model": model,
        "messages": turn.messages,
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if backend == "llama.cpp":
        body["cache_prompt"] = cache_prompt
        body["id_slot"] = id_slot

    started = time.perf_counter()
    ttft_ms: float | None = None
    usage: dict[str, Any] = {}
    timings: dict[str, Any] = {}
    fingerprint: str | None = None

    with client.stream("POST", f"{endpoint}/v1/chat/completions", json=body) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                break
            chunk = json.loads(raw)
            if fingerprint is None and isinstance(chunk.get("system_fingerprint"), str):
                fingerprint = chunk["system_fingerprint"]
            if ttft_ms is None:
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    if delta.get("content") or delta.get("reasoning_content"):
                        ttft_ms = (time.perf_counter() - started) * 1000.0
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            if isinstance(chunk.get("timings"), dict):
                timings = chunk["timings"]

    total_latency_ms = (time.perf_counter() - started) * 1000.0
    if ttft_ms is None:
        ttft_ms = total_latency_ms

    details = usage.get("prompt_tokens_details") or {}
    cached_tokens = int(details.get("cached_tokens", timings.get("cache_n", 0)) or 0)
    prompt_tokens = int(
        usage.get(
            "prompt_tokens",
            int(timings.get("prompt_n", 0) or 0) + cached_tokens,
        )
        or 0
    )
    completion_tokens = int(usage.get("completion_tokens", timings.get("predicted_n", 0)) or 0)
    prompt_eval_ms = float(timings["prompt_ms"]) if "prompt_ms" in timings else None

    return TurnMeasurement(
        strategy=turn.strategy,
        conversation_id=turn.conversation_id,
        turn_index=turn.turn_index,
        prompt_tokens=prompt_tokens,
        cached_tokens=cached_tokens,
        completion_tokens=completion_tokens,
        ttft_ms=ttft_ms,
        total_latency_ms=total_latency_ms,
        prompt_eval_ms=prompt_eval_ms,
        compaction_events=turn.compaction_events,
        system_fingerprint=fingerprint,
        node=turn.node,
    )


def _summarise_arm(
    measurements: list[TurnMeasurement],
    metrics_delta: dict[str, float],
) -> dict[str, Any]:
    total_prompt = sum(m.prompt_tokens for m in measurements)
    total_cached = sum(m.cached_tokens for m in measurements)
    steady = [m for m in measurements if m.turn_index >= 2]
    steady_prompt = sum(m.prompt_tokens for m in steady)
    steady_cached = sum(m.cached_tokens for m in steady)
    turn1 = [m.cached_tokens for m in measurements if m.turn_index == 1]

    ttfts = [m.ttft_ms for m in measurements]
    prompt_evals = [m.prompt_eval_ms for m in measurements if m.prompt_eval_ms is not None]
    totals = [m.total_latency_ms for m in measurements]
    convs = len({m.conversation_id for m in measurements})

    by_node: dict[str, dict[str, Any]] = {}
    for node_name in sorted({m.node for m in measurements}):
        sub = [m for m in measurements if m.node == node_name]
        np = sum(m.prompt_tokens for m in sub)
        nc = sum(m.cached_tokens for m in sub)
        npe = [m.prompt_eval_ms for m in sub if m.prompt_eval_ms is not None]
        by_node[node_name] = {
            "calls": len(sub),
            "prompt_tokens": np,
            "cached_tokens": nc,
            "uncached_tokens": max(0, np - nc),
            "kv_cache_hit_ratio": (nc / np) if np > 0 else 0.0,
            "ttft_mean_ms": statistics.mean([m.ttft_ms for m in sub]) if sub else 0.0,
            "prompt_eval_mean_ms": statistics.mean(npe) if npe else None,
        }

    return {
        "turns": len(measurements),
        "conversations": convs,
        "compactions": sum(m.compaction_events for m in measurements),
        "total_prompt_tokens": total_prompt,
        "total_cached_tokens": total_cached,
        "total_uncached_tokens": max(0, total_prompt - total_cached),
        "kv_cache_hit_ratio": (total_cached / total_prompt) if total_prompt > 0 else 0.0,
        "steady_state_hit_ratio": (steady_cached / steady_prompt) if steady_prompt > 0 else 0.0,
        "turn1_max_cached_tokens": max(turn1) if turn1 else 0,
        "ttft_p50_ms": _percentile(ttfts, 0.50),
        "ttft_p95_ms": _percentile(ttfts, 0.95),
        "ttft_mean_ms": statistics.mean(ttfts) if ttfts else 0.0,
        "prompt_eval_p50_ms": _percentile(prompt_evals, 0.50) if prompt_evals else None,
        "prompt_eval_p95_ms": _percentile(prompt_evals, 0.95) if prompt_evals else None,
        "prompt_eval_mean_ms": statistics.mean(prompt_evals) if prompt_evals else None,
        "total_latency_mean_ms": statistics.mean(totals) if totals else 0.0,
        "by_node": by_node,
        "metrics_delta": metrics_delta,
    }


def _attach_speedups(arms: dict[str, dict[str, Any]]) -> None:
    nocache = arms.get("chunked_nocache")
    sliding = arms.get("sliding")
    pairs = (
        ("item1_answer_legacy", "item1_answer_prefix"),
        ("item2_l4_heavy", "item2_l0_l1_hoisted"),
    )
    for data in arms.values():
        ttft = data["ttft_mean_ms"]
        p50 = data["ttft_p50_ms"]
        pe = data["prompt_eval_mean_ms"]
        data["ttft_speedup_vs_nocache"] = (
            (nocache["ttft_mean_ms"] / ttft) if nocache and ttft > 0 else None
        )
        data["ttft_p50_speedup_vs_nocache"] = (
            (nocache["ttft_p50_ms"] / p50) if nocache and p50 > 0 else None
        )
        data["prompt_speedup_vs_nocache"] = (
            (nocache["prompt_eval_mean_ms"] / pe)
            if nocache and nocache["prompt_eval_mean_ms"] and pe and pe > 0
            else None
        )
        data["ttft_speedup_vs_sliding"] = (
            (sliding["ttft_mean_ms"] / ttft) if sliding and ttft > 0 else None
        )
    for before_key, after_key in pairs:
        if before_key in arms and after_key in arms:
            before, after = arms[before_key], arms[after_key]
            after["ttft_speedup_vs_before"] = (
                (before["ttft_mean_ms"] / after["ttft_mean_ms"])
                if after["ttft_mean_ms"] > 0
                else None
            )
            after["prompt_speedup_vs_before"] = (
                (before["prompt_eval_mean_ms"] / after["prompt_eval_mean_ms"])
                if before["prompt_eval_mean_ms"]
                and after["prompt_eval_mean_ms"]
                and after["prompt_eval_mean_ms"] > 0
                else None
            )
            after["uncached_tokens_saved"] = (
                before["total_uncached_tokens"] - after["total_uncached_tokens"]
            )


def _load_prompts_jsonl(path: Path) -> dict[str, list[KVTurnPrompt]]:
    by_strategy: dict[str, list[KVTurnPrompt]] = {}
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        strat = str(row["strategy"])
        messages = row.get("messages") or [{"role": "user", "content": str(row["user_message"])}]
        by_strategy.setdefault(strat, []).append(
            KVTurnPrompt(
                strategy=strat,  # type: ignore[arg-type]
                conversation_id=str(row.get("scenario_id", "conv-01")),
                turn_index=int(row.get("turn", idx)),
                messages=messages,
                prefix_hash="",
                stable_hash="",
                compaction_events=0,
                estimated_total_tokens=0,
            )
        )
    return by_strategy


def run_kv_benchmark(
    *,
    prompts_path: Path | None = None,
    vllm_url: str | None = None,
    base_url: str | None = None,
    model: str = "qwen3-30b-a3b",
    backend: str = "auto",
    gpu_name: str | None = None,
    conversations: int = 3,
    turns_per_conv: int = 20,
    max_tokens: int = 16,
    history_budget: int = 600,
    sliding_window_turns: int = 3,
    chunk_turns: int = 6,
    low_watermark: float = 0.6,
    id_slot: int = 0,
    mode: str = "strategies",
    strategies: tuple[ContextStrategy, ...] = STRATEGIES,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Run real-GPU KV prefix-cache benchmark or skip cleanly without a GPU/server."""
    endpoint_arg = base_url or vllm_url
    if not endpoint_arg and not has_nvidia_gpu():
        return {"status": "skipped", "reason": "no GPU available"}
    if prompts_path is not None and not prompts_path.exists():
        return {"status": "skipped", "reason": "prompts.jsonl not provided"}

    endpoint = (endpoint_arg or "http://127.0.0.1:8001").rstrip("/")
    run_nonce = uuid4().hex[:6]

    if prompts_path is not None:
        workload_by_arm = _load_prompts_jsonl(prompts_path)
        arm_order = list(workload_by_arm.keys())
    elif mode == "optimizations":
        arm_order = list(OPT_ARMS)
        workload_by_arm = {
            arm: build_optimization_workload(
                arm,
                conversations=conversations,
                turns_per_conv=turns_per_conv,
                history_budget=history_budget,
                chunk_turns=chunk_turns,
                low_watermark=low_watermark,
                run_nonce=run_nonce,
            )
            for arm in arm_order
        }
    else:
        arm_order = list(strategies)
        workload_by_arm = {
            arm: build_kv_workload(
                arm,
                conversations=conversations,
                turns_per_conv=turns_per_conv,
                history_budget=history_budget,
                sliding_window_turns=sliding_window_turns,
                chunk_turns=chunk_turns,
                low_watermark=low_watermark,
                run_nonce=run_nonce,
            )
            for arm in arm_order
        }

    client_kwargs: dict[str, Any] = {"timeout": 120.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    arm_summaries: dict[str, dict[str, Any]] = {}
    fingerprints: set[str] = set()
    detected_backend = backend

    with httpx.Client(**client_kwargs) as client:
        probe_metrics = _scrape_metrics(client, endpoint)
        detected_backend = _detect_backend(probe_metrics, backend)

        # Warm GPU clocks and pre-populate shared L0_global uniformly before Arm 1.
        warmup_body: dict[str, Any] = {
            "model": model,
            "messages": build_shared_l0_warmup(),
            "max_tokens": 4,
            "temperature": 0.0,
        }
        if detected_backend == "llama.cpp":
            warmup_body["cache_prompt"] = True
            warmup_body["id_slot"] = id_slot
        client.post(f"{endpoint}/v1/chat/completions", json=warmup_body).raise_for_status()

        for arm in arm_order:
            turns = workload_by_arm[arm]
            cache_prompt = arm != "chunked_nocache"
            grouped: dict[str, list[KVTurnPrompt]] = {}
            for t in turns:
                grouped.setdefault(t.conversation_id, []).append(t)

            measurements: list[TurnMeasurement] = []
            conv_deltas: list[dict[str, float]] = []

            for conv_id, conv_turns in grouped.items():
                _flush_slot(
                    client,
                    endpoint,
                    model=model,
                    id_slot=id_slot,
                    backend=detected_backend,
                    nonce=f"{run_nonce}-{arm}-{conv_id}",
                )
                m_before = _scrape_metrics(client, endpoint)
                for turn in conv_turns:
                    meas = _stream_turn(
                        client,
                        endpoint,
                        model=model,
                        turn=turn,
                        max_tokens=max_tokens,
                        cache_prompt=cache_prompt,
                        id_slot=id_slot,
                        backend=detected_backend,
                    )
                    measurements.append(meas)
                    if meas.system_fingerprint:
                        fingerprints.add(meas.system_fingerprint)
                m_after = _scrape_metrics(client, endpoint)
                conv_deltas.append(_compute_metrics_delta(m_before, m_after, detected_backend))

            summary = _summarise_arm(measurements, _merge_deltas(conv_deltas))
            arm_summaries[arm] = summary
            logger.info(
                "Arm %-15s | hit=%.1f%% (steady=%.1f%%) | TTFT mean=%.1f ms (P50=%.1f ms) | "
                "prompt_eval=%s",
                arm,
                summary["kv_cache_hit_ratio"] * 100,
                summary["steady_state_hit_ratio"] * 100,
                summary["ttft_mean_ms"],
                summary["ttft_p50_ms"],
                f"{summary['prompt_eval_mean_ms']:.1f} ms"
                if summary["prompt_eval_mean_ms"] is not None
                else "n/a",
            )

    _attach_speedups(arm_summaries)
    sha, dirty = _git_provenance()
    resolved_gpu = gpu_name or detect_local_gpu() or "remote self-hosted GPU"

    return {
        "status": "completed",
        "backend": detected_backend,
        "model": model,
        "gpu": resolved_gpu,
        "system_fingerprint": sorted(fingerprints)[0] if fingerprints else None,
        "git_sha": sha,
        "dirty": dirty,
        "date": datetime.now(UTC).isoformat(),
        "workload": {
            "mode": mode,
            "source": str(prompts_path) if prompts_path else f"atlas_context_builder:{mode}",
            "conversations": conversations if prompts_path is None else None,
            "turns_per_conv": turns_per_conv if prompts_path is None else None,
            "max_tokens": max_tokens,
            "history_budget": history_budget,
            "sliding_window_turns": sliding_window_turns,
            "chunk_turns": chunk_turns,
            "low_watermark": low_watermark,
        },
        "arms": arm_summaries,
        "mean_latency_s": {
            k: v["total_latency_mean_ms"] / 1000.0 for k, v in arm_summaries.items()
        },
    }


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(
        description="Self-hosted GPU KV prefix-cache benchmark (llama-server or vLLM)."
    )
    parser.add_argument("--prompts", type=Path, default=None)
    parser.add_argument("--base-url", type=str, default=None)
    parser.add_argument("--vllm-url", type=str, default=None)
    parser.add_argument("--model", type=str, default="qwen3-30b-a3b")
    parser.add_argument(
        "--backend", choices=("auto", "llama.cpp", "vllm", "openai-compatible"), default="auto"
    )
    parser.add_argument("--gpu-name", type=str, default=None)
    parser.add_argument("--conversations", type=int, default=3)
    parser.add_argument("--turns", type=int, default=20)
    parser.add_argument("--max-tokens", type=int, default=16)
    parser.add_argument("--history-budget", type=int, default=600)
    parser.add_argument("--sliding-window-turns", type=int, default=3)
    parser.add_argument("--chunk-turns", type=int, default=6)
    parser.add_argument("--id-slot", type=int, default=0)
    parser.add_argument("--mode", choices=("strategies", "optimizations"), default="strategies")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    result = run_kv_benchmark(
        prompts_path=args.prompts,
        vllm_url=args.vllm_url,
        base_url=args.base_url,
        model=args.model,
        backend=args.backend,
        gpu_name=args.gpu_name,
        conversations=args.conversations,
        turns_per_conv=args.turns,
        max_tokens=args.max_tokens,
        history_budget=args.history_budget,
        sliding_window_turns=args.sliding_window_turns,
        chunk_turns=args.chunk_turns,
        id_slot=args.id_slot,
        mode=args.mode,
    )
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        logger.info("Saved KV benchmark result to %s", args.output)
    logger.info("KV benchmark status: %s", result.get("status"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
