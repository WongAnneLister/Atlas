"""Offline tests for Commit 35: strategy hash sequences, cost decomposition, and KV skip."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from eval.context_ab import decompose_cost
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from support_agent.config import REPO_ROOT
from support_agent.context.builder import ContextBuilder
from support_agent.context.settings import ContextSettings
from support_agent.memory.settings import ShortTermMemorySettings
from support_agent.memory.short_term.compaction import SummaryBlock, compact_history


def _simulate_strategy(strategy: str, n_turns: int = 12) -> tuple[int, int]:
    """Return (prefix_breaks, l2_changes) across n_turns on a fixed fake conversation."""
    ctx_cfg = ContextSettings(
        strategy=strategy,  # type: ignore[arg-type]
        sliding_window_turns=3,
        hard_history_turn_cap=50,
    )
    st_cfg = ShortTermMemorySettings(
        enabled=(strategy != "sliding"),
        strategy="rolling" if strategy == "rolling" else "chunked",
        history_budget=180,
        summary_budget=5000,
        chunk_turns=3,
        low_watermark=0.5,
    )
    builder = ContextBuilder(ctx_cfg)
    history: list[BaseMessage] = []
    blocks: list[SummaryBlock] = []
    start = 0
    prev_prefix: list[tuple[str, object]] = []
    prev_l2: list[str] = []
    prefix_breaks = 0
    l2_changes = 0

    for turn in range(1, n_turns + 1):
        if strategy != "sliding" and history:
            comp = compact_history(
                history,
                active_history_start=start,
                existing_blocks=blocks,
                current_turn=turn,
                settings=st_cfg,
                builder=builder,
            )
            blocks = comp.blocks
            start = comp.active_history_start

        built = builder.build(
            "answer",
            task_prompt="Answer from sources.",
            user_text=f"Turn {turn} question?",
            compacted_blocks=[b.text for b in blocks],
            history=history[start:],
        )
        cur_prefix = [(m.type, m.content) for m in built.messages[: built.prefix_message_count]]
        cur_l2 = [b.text for b in blocks]
        if prev_prefix and cur_prefix[: len(prev_prefix)] != prev_prefix:
            prefix_breaks += 1
        if prev_l2 and cur_l2 != prev_l2:
            l2_changes += 1
        prev_prefix = cur_prefix
        prev_l2 = cur_l2
        history.append(HumanMessage(content=f"Turn {turn} customer message " + "word " * 15))
        history.append(AIMessage(content=f"Turn {turn} assistant reply " + "info " * 15))
    return prefix_breaks, l2_changes


def test_strategy_prefix_hash_sequences() -> None:
    sliding_breaks, _ = _simulate_strategy("sliding", n_turns=12)
    rolling_breaks, rolling_l2 = _simulate_strategy("rolling", n_turns=12)
    chunked_breaks, _ = _simulate_strategy("chunked", n_turns=12)

    # Sliding breaks the prefix on every single turn once window (3 turns) fills: >= 7 breaks.
    assert sliding_breaks >= 7
    # Rolling rewrites L2 repeatedly.
    assert rolling_l2 >= 2
    assert rolling_breaks >= 2
    # Chunked breaks prefix ONLY at compaction points (strictly fewer than sliding).
    assert 1 <= chunked_breaks < sliding_breaks


def test_cost_decomposition_math() -> None:
    calls: list[dict[str, Any]] = [
        {
            "input_tokens": 1000,
            "cache_read_tokens": 800,
            "cache_write_tokens": 0,
            "output_tokens": 100,
        },
        {
            "input_tokens": 500,
            "cache_read_tokens": 200,
            "cache_write_tokens": 100,
            "output_tokens": 50,
        },
    ]
    cached = decompose_cost(calls, cache_read_multiplier=0.1, cache_write_multiplier=1.0)
    assert cached["total_input_tokens"] == 1500.0
    assert cached["cache_read_tokens"] == 1000.0
    assert cached["cache_write_tokens"] == 100.0
    assert cached["uncached_input_tokens"] == 400.0
    assert cached["output_tokens"] == 150.0
    # 400 uncached + 100*1.0 write + 1000*0.1 read = 600.0
    assert cached["effective_input_units"] == 600.0
    assert abs(cached["cache_hit_ratio"] - (1000.0 / 1500.0)) < 1e-9

    nocache = decompose_cost(
        calls, cache_read_multiplier=0.1, cache_write_multiplier=1.0, ignore_cache_discount=True
    )
    assert nocache["effective_input_units"] == 1500.0


def test_kv_benchmark_skips_cleanly_without_gpu(monkeypatch: Any) -> None:
    script = REPO_ROOT / "bench" / "kv" / "run_kv_bench.py"
    spec = importlib.util.spec_from_file_location("run_kv_bench", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setattr(mod, "has_nvidia_gpu", lambda: False)
    result = mod.run_kv_benchmark(prompts_path=Path("nonexistent.jsonl"), vllm_url=None)
    assert result["status"] == "skipped"
    assert "no GPU" in result["reason"]


def test_stable_prefix_ignores_growing_history_and_tracks_compaction() -> None:
    from eval.context_ab import _prefix_change_rate
    from eval.sim.models import ConversationTranscript, SimTurn

    builder = ContextBuilder(ContextSettings(), llm_provider="deepseek")
    history: list[BaseMessage] = []
    calls = []
    for turn in range(1, 5):
        blocks = ["frozen summary"] if turn >= 4 else []
        built = builder.build(
            "tools", task_prompt="T", user_text=f"q{turn}", history=history, compacted_blocks=blocks
        )
        calls.append(
            {"node": "tools", "prefix_hash": built.prefix_hash, "stable_hash": built.stable_hash}
        )
        history = [*history, HumanMessage(content=f"q{turn}"), AIMessage(content=f"a{turn}")]
    # The full prefix changes every turn; only the compaction at turn 4 changes L0..L2.
    assert len({c["prefix_hash"] for c in calls}) == 4
    assert len({c["stable_hash"] for c in calls}) == 2
    transcript = ConversationTranscript(
        scenario_id="s",
        category="topic_switch",
        customer_id="CUST-0001",
        turns=[
            SimTurn(turn_index=i + 1, user_message="u", context_calls=[c])
            for i, c in enumerate(calls)
        ],
    )
    assert _prefix_change_rate([transcript]) == 1 / 3

    old = transcript.model_copy(deep=True)
    for turn in old.turns:
        turn.context_calls = [{"node": "tools", "prefix_hash": "x"}]
    assert _prefix_change_rate([old]) is None


def test_rerender_keeps_the_runs_provenance_and_labels_the_counterfactual(tmp_path: Path) -> None:
    import json

    from eval.context_ab import rerender

    agg = {
        "task_success": {"mean": 0.5, "low": 0.0, "high": 1.0, "n": 2},
        "fact_retention": {"mean": None, "low": None, "high": None, "n": 0},
        "redundant_questions": {"mean": 0.0, "low": 0.0, "high": 0.0, "n": 2},
    }
    cost = {
        "total_input_tokens": 100.0,
        "uncached_input_tokens": 20.0,
        "cache_write_tokens": 0.0,
        "cache_read_tokens": 80.0,
        "output_tokens": 10.0,
        "effective_input_units": 28.0,
        "cache_hit_ratio": 0.8,
    }
    arm = {
        "aggregate": agg,
        "cost": cost,
        "prefix_change_rate": None,
        "mean_history_tokens": 1.0,
        "effective_input_units_per_conv": 14.0,
        "latency_p50_s": 1.0,
        "latency_p95_s": 2.0,
        "cumulative_units_by_turn": [],
    }
    arms = {name: arm for name in ("sliding", "rolling", "chunked", "chunked_nocache")}
    run = tmp_path / "context-ab-x"
    run.mkdir()
    (run / "metrics.json").write_text(json.dumps({"arms": arms, "sweep": []}))
    (run / "run.json").write_text(
        json.dumps(
            {
                "git_sha": "abc123",
                "dirty": False,
                "config_hash": "cfg",
                "models": {"fast": "f", "main": "m"},
                "simulator_model": "fast",
                "date": "2026-11-26T00:00:00+00:00",
            }
        )
    )
    transcript = {"scenario_id": "s1", "repeat_index": 0}
    (run / "items.jsonl").write_text(
        json.dumps({"arm": "chunked", "split": "test", "transcript": transcript}) + "\n"
    )
    report = tmp_path / "report.md"
    assert rerender(run, report, tmp_path / "chart.png") == 0
    text = report.read_text()
    assert "- Git SHA: `abc123` (dirty: False)" in text
    assert "Re-rendered without model calls from saved run `context-ab-x`" in text
    assert (
        "| `chunked_nocache` | 50.00% [0.00%, 100.00%] | n/a | 0.00 [0.00, 0.00] | 80.0% |" in text
    )
    assert "counterfactual" in text
    assert "## 5. KV-level view (self-hosted vLLM)" in text


def test_kv_workload_isolates_arms_and_preserves_l0_prefix() -> None:
    from bench.kv.workload import STRATEGIES, build_kv_workload

    by_arm = {
        arm: build_kv_workload(arm, conversations=1, turns_per_conv=12, run_nonce="test01")
        for arm in STRATEGIES
    }
    l0_values = {turns[0].messages[0]["content"] for turns in by_arm.values()}
    assert len(l0_values) == 1, "All arms must share identical L0_global system preamble"

    l1_values = [turns[0].messages[1]["content"] for turns in by_arm.values()]
    assert len(set(l1_values)) == len(STRATEGIES), "L1_session must isolate arms against bleed"
    assert len({len(v) for v in l1_values}) == 1, "Arm isolation IDs must have identical length"

    assert sum(t.compaction_events for t in by_arm["sliding"]) == 0
    assert sum(t.compaction_events for t in by_arm["chunked"]) >= 1
    assert sum(t.compaction_events for t in by_arm["rolling"]) >= 1


def test_kv_benchmark_llama_server_streaming_and_metrics() -> None:
    import json

    import httpx
    from bench.kv.run_kv_bench import parse_prometheus_metrics, run_kv_benchmark

    # Verify Prometheus parser handles labeled series and comments.
    parsed = parse_prometheus_metrics(
        "# HELP metric comment\n"
        'vllm:gpu_prefix_cache_hits_total{model="q"} 40\n'
        'vllm:gpu_prefix_cache_hits_total{model="r"} 60\n'
        "llamacpp:prompt_tokens_total 123\n"
    )
    assert parsed["vllm:gpu_prefix_cache_hits_total"] == 100.0
    assert parsed["llamacpp:prompt_tokens_total"] == 123.0

    # Stateful fake llama-server tracking a single slot prefix + Prometheus counters.
    state: dict[str, Any] = {
        "slot_tokens": [],
        "processed": 0.0,
        "cached": 0.0,
        "prompt_s": 0.0,
        "predicted": 0.0,
    }

    def _tokenise(messages: list[dict[str, str]]) -> list[str]:
        tokens: list[str] = []
        for m in messages:
            tokens.append(f"<{m['role']}>")
            tokens.extend(m["content"].split())
        return tokens

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/metrics":
            body = (
                f"llamacpp:prompt_tokens_total {state['processed']:.0f}\n"
                f"llamacpp:prompt_tokens_cached_total {state['cached']:.0f}\n"
                f"llamacpp:prompt_seconds_total {state['prompt_s']:.3f}\n"
                f"llamacpp:tokens_predicted_total {state['predicted']:.0f}\n"
            )
            return httpx.Response(200, text=body)

        payload = json.loads(request.content.decode("utf-8"))
        tokens = _tokenise(payload["messages"])
        cache_prompt = bool(payload.get("cache_prompt", True))
        if cache_prompt:
            prev = state["slot_tokens"]
            common = 0
            for a, b in zip(prev, tokens, strict=False):
                if a == b:
                    common += 1
                else:
                    break
            cached_n = common
            state["slot_tokens"] = tokens
        else:
            cached_n = 0

        prompt_n = max(1, len(tokens) - cached_n)
        prompt_ms = prompt_n * 0.5
        state["processed"] += prompt_n
        state["cached"] += cached_n
        state["prompt_s"] += prompt_ms / 1000.0
        state["predicted"] += 4

        if not payload.get("stream"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        chunks = [
            {
                "choices": [{"index": 0, "delta": {"content": "Hello"}, "finish_reason": None}],
                "system_fingerprint": "b12843-mock",
            },
            {
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "system_fingerprint": "b12843-mock",
            },
            {
                "choices": [],
                "system_fingerprint": "b12843-mock",
                "usage": {
                    "prompt_tokens": len(tokens),
                    "completion_tokens": 4,
                    "total_tokens": len(tokens) + 4,
                    "prompt_tokens_details": {"cached_tokens": cached_n},
                },
                "timings": {
                    "cache_n": cached_n,
                    "prompt_n": prompt_n,
                    "prompt_ms": prompt_ms,
                    "predicted_n": 4,
                },
            },
        ]
        sse = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    result = run_kv_benchmark(
        base_url="http://mock-gpu:8080",
        model="qwen3-30b-a3b",
        gpu_name="Mock RTX 5070 Ti",
        conversations=1,
        turns_per_conv=8,
        max_tokens=8,
        transport=httpx.MockTransport(handler),
    )
    assert result["status"] == "completed"
    assert result["backend"] == "llama.cpp"
    assert result["gpu"] == "Mock RTX 5070 Ti"
    assert result["system_fingerprint"] == "b12843-mock"

    arms = result["arms"]
    assert arms["chunked_nocache"]["kv_cache_hit_ratio"] == 0.0
    assert arms["chunked"]["kv_cache_hit_ratio"] > 0.3
    assert arms["chunked"]["kv_cache_hit_ratio"] > arms["sliding"]["kv_cache_hit_ratio"]
    assert arms["chunked"]["prompt_speedup_vs_nocache"] > 1.2
    # /metrics counter delta must match summed per-request KV cache hit ratio.
    assert (
        abs(
            arms["chunked"]["metrics_delta"]["kv_cache_hit_ratio"]
            - arms["chunked"]["kv_cache_hit_ratio"]
        )
        < 1e-6
    )


def test_rerender_includes_real_gpu_kv_table(tmp_path: Path) -> None:
    import json

    from eval.context_ab import rerender

    agg = {
        "task_success": {"mean": 0.5, "low": 0.0, "high": 1.0, "n": 2},
        "fact_retention": {"mean": None, "low": None, "high": None, "n": 0},
        "redundant_questions": {"mean": 0.0, "low": 0.0, "high": 0.0, "n": 2},
    }
    cost = {
        "total_input_tokens": 100.0,
        "uncached_input_tokens": 20.0,
        "cache_write_tokens": 0.0,
        "cache_read_tokens": 80.0,
        "output_tokens": 10.0,
        "effective_input_units": 28.0,
        "cache_hit_ratio": 0.8,
    }
    arm = {
        "aggregate": agg,
        "cost": cost,
        "prefix_change_rate": None,
        "mean_history_tokens": 1.0,
        "effective_input_units_per_conv": 14.0,
        "latency_p50_s": 1.0,
        "latency_p95_s": 2.0,
        "cumulative_units_by_turn": [],
    }
    run = tmp_path / "context-ab-gpu"
    run.mkdir()
    (run / "metrics.json").write_text(
        json.dumps(
            {
                "arms": {k: arm for k in ("sliding", "rolling", "chunked", "chunked_nocache")},
                "sweep": [],
            }
        )
    )
    (run / "run.json").write_text(
        json.dumps(
            {
                "git_sha": "abc123",
                "dirty": False,
                "config_hash": "cfg",
                "models": {"fast": "f", "main": "m"},
                "simulator_model": "fast",
                "date": "2026-11-26T00:00:00+00:00",
            }
        )
    )
    (run / "items.jsonl").write_text(
        json.dumps(
            {
                "arm": "chunked",
                "split": "test",
                "transcript": {"scenario_id": "s1", "repeat_index": 0},
            }
        )
        + "\n"
    )
    kv_arm = lambda hit, ttft, pe, sp: {  # noqa: E731
        "total_prompt_tokens": 10000,
        "total_cached_tokens": int(10000 * hit),
        "kv_cache_hit_ratio": hit,
        "steady_state_hit_ratio": min(1.0, hit + 0.05) if hit > 0 else 0.0,
        "ttft_p50_ms": ttft,
        "ttft_p95_ms": ttft * 1.4,
        "ttft_mean_ms": ttft,
        "prompt_eval_mean_ms": pe,
        "ttft_speedup_vs_nocache": sp,
        "ttft_p50_speedup_vs_nocache": sp,
        "prompt_speedup_vs_nocache": sp,
        "ttft_speedup_vs_sliding": 1.2,
        "metrics_delta": {"kv_cache_hit_ratio": hit},
    }
    kv_json = tmp_path / "kv_bench.json"
    kv_json.write_text(
        json.dumps(
            {
                "status": "completed",
                "backend": "llama.cpp",
                "model": "qwen3-30b-a3b",
                "gpu": "NVIDIA GeForce RTX 5070 Ti, 16303 MiB, 576.88",
                "system_fingerprint": "b12843-918fe468d",
                "git_sha": "def456",
                "dirty": False,
                "date": "2026-12-01T00:00:00+00:00",
                "workload": {
                    "conversations": 3,
                    "turns_per_conv": 20,
                    "history_budget": 600,
                    "sliding_window_turns": 3,
                    "chunk_turns": 6,
                    "max_tokens": 16,
                },
                "arms": {
                    "sliding": kv_arm(0.40, 600.0, 580.0, 2.0),
                    "rolling": kv_arm(0.55, 500.0, 480.0, 2.4),
                    "chunked": kv_arm(0.68, 420.0, 400.0, 2.86),
                    "chunked_nocache": kv_arm(0.0, 1200.0, 1180.0, 1.0),
                },
            }
        )
    )
    report = tmp_path / "report.md"
    assert rerender(run, report, tmp_path / "chart.png", kv_result_path=kv_json) == 0
    text = report.read_text()
    assert "- Git SHA: `abc123` (dirty: False)" in text
    assert "## 5. KV-level view (self-hosted GPU)" in text
    assert "NVIDIA GeForce RTX 5070 Ti" in text
    assert "68.0%" in text
    assert "2.86x" in text


def test_kv_optimization_benchmark_before_after_pairs(tmp_path: Path) -> None:
    import json

    import httpx
    from bench.kv.run_kv_bench import run_kv_benchmark
    from eval.context_ab import _render_kv_opt_section

    state: dict[str, Any] = {
        "slot_tokens": [],
        "processed": 0.0,
        "cached": 0.0,
        "prompt_s": 0.0,
        "predicted": 0.0,
    }

    def _tokenise(messages: list[dict[str, str]]) -> list[str]:
        tokens: list[str] = []
        for m in messages:
            tokens.append(f"<{m['role']}>")
            tokens.extend(m["content"].split())
        return tokens

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/metrics":
            body = (
                f"llamacpp:prompt_tokens_total {state['processed']:.0f}\n"
                f"llamacpp:prompt_tokens_cached_total {state['cached']:.0f}\n"
                f"llamacpp:prompt_seconds_total {state['prompt_s']:.3f}\n"
                f"llamacpp:tokens_predicted_total {state['predicted']:.0f}\n"
            )
            return httpx.Response(200, text=body)

        payload = json.loads(request.content.decode("utf-8"))
        tokens = _tokenise(payload["messages"])
        prev = state["slot_tokens"]
        common = 0
        for a, b in zip(prev, tokens, strict=False):
            if a == b:
                common += 1
            else:
                break
        state["slot_tokens"] = tokens
        prompt_n = max(1, len(tokens) - common)
        prompt_ms = prompt_n * 0.5
        state["processed"] += prompt_n
        state["cached"] += common
        state["prompt_s"] += prompt_ms / 1000.0
        state["predicted"] += 4

        if not payload.get("stream"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        chunks = [
            {
                "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": None}],
                "system_fingerprint": "b12843-opt",
            },
            {
                "choices": [],
                "system_fingerprint": "b12843-opt",
                "usage": {
                    "prompt_tokens": len(tokens),
                    "completion_tokens": 4,
                    "prompt_tokens_details": {"cached_tokens": common},
                },
                "timings": {"cache_n": common, "prompt_n": prompt_n, "prompt_ms": prompt_ms},
            },
        ]
        sse = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    result = run_kv_benchmark(
        base_url="http://mock-gpu:8080",
        model="qwen3-30b-a3b",
        gpu_name="Mock RTX 5070 Ti",
        conversations=1,
        turns_per_conv=8,
        max_tokens=8,
        mode="optimizations",
        transport=httpx.MockTransport(handler),
    )
    assert result["status"] == "completed"
    arms = result["arms"]
    # Item 1: prefix-stable answer node beats legacy answer layout on KV hit ratio.
    assert (
        arms["item1_answer_prefix"]["kv_cache_hit_ratio"]
        > arms["item1_answer_legacy"]["kv_cache_hit_ratio"]
    )
    assert (
        arms["item1_answer_prefix"]["by_node"]["answer"]["kv_cache_hit_ratio"]
        > arms["item1_answer_legacy"]["by_node"]["answer"]["kv_cache_hit_ratio"]
    )
    # Item 2: hoisting static session_context to L1 + shared rules to L0 cuts uncached tokens.
    assert (
        arms["item2_l0_l1_hoisted"]["kv_cache_hit_ratio"]
        > arms["item2_l4_heavy"]["kv_cache_hit_ratio"]
    )
    assert arms["item2_l0_l1_hoisted"]["uncached_tokens_saved"] > 0

    rendered = "\n".join(_render_kv_opt_section(result))
    assert "### 5b. Prefix-sharing and L0/L1 hoisting optimizations" in rendered
    assert "item1_answer_prefix" in rendered
    assert "item2_l0_l1_hoisted" in rendered
