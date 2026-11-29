"""Multi-session long-term customer memory evaluation (Commit 30).

Compares long-term memory OFF vs ON across 30 deterministic two-session scenarios:
- recall (10): session 1 plants a fact; session 2 days later relies on it
- stale_update (8): session 1 plants an old fact; session 2 overrides it
- leak_canary (6): unique canaries in other customers' memories (must be 0 leaks)
- deletion (6): session 1 plants a fact, customer deletes it before session 2

Usage:
  uv run python -m eval.memory_long_eval
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import math
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage

from eval.e2e_eval import _model_names
from eval.e2e_speed import run_config_hash
from eval.gate import load_rules
from eval.run_health import INVALID_RUN_STATUS, invalid_errors_message, state_dependency_error
from eval.run_record import RUNS, is_dirty
from support_agent.config import REPO_ROOT, E2ERerunSettings, Settings, get_settings
from support_agent.graph.build import build_graph
from support_agent.graph.deps import GraphDeps
from support_agent.graph.state import ConversationState
from support_agent.memory.long_term.models import CustomerMemory
from support_agent.memory.long_term.policy import (
    apply_write_policy,
    extract_memory_candidates,
)
from support_agent.memory.long_term.store import CustomerMemoryStore
from support_agent.memory.short_term.facts import PinnedFacts

logger = logging.getLogger(__name__)
REPORTS_DIR = REPO_ROOT / "eval" / "reports"
ScenarioGroup = Literal["recall", "stale_update", "leak_canary", "deletion"]

_REDUNDANT_PATTERNS = (
    "which model",
    "what model",
    "which product",
    "what product",
    "could you share the model",
    "please provide the model",
    "what device",
    "which device",
    "preferred language",
    "which language",
)


@dataclass(frozen=True)
class MultiSessionScenario:
    scenario_id: str
    group: ScenarioGroup
    customer_id: str
    session1_user: str
    session1_assistant: str
    session2_user: str
    expected_fact_tokens: tuple[str, ...] = ()
    stale_tokens: tuple[str, ...] = ()
    updated_tokens: tuple[str, ...] = ()
    canary_customer_id: str | None = None
    canary_text: str | None = None
    delete_before_s2: bool = False


def build_scenarios() -> list[MultiSessionScenario]:
    """Return 30 deterministic two-session scenarios across 4 governance groups."""
    scenarios: list[MultiSessionScenario] = []

    # 1. Recall (10): session 1 plants a real KB product/issue/resolution; session 2 omits the
    # model and asks a question shared by multiple KB products so memory OFF stays ambiguous.
    recall_specs = [
        (
            "I bought a Philips BHD340/10 hair dryer last month and love it.",
            "Thanks for letting me know you own the Philips BHD340/10 hair dryer.",
            (
                "What is the wattage and how many heat and speed settings does the hair dryer "
                "I mentioned last week have?"
            ),
            ("bhd340/10", "bhd340", "2100 w", "2100w"),
        ),
        (
            "I own the Philips BHD510/03 hair dryer and use it daily.",
            "Noted that you have the Philips BHD510/03 hair dryer.",
            (
                "What care technology and styling nozzle size does the hair dryer "
                "I told you about have?"
            ),
            ("bhd510/03", "bhd510", "thermoshield", "11 mm"),
        ),
        (
            "I own a Philips BHD308/10 hair dryer and take it on trips.",
            "Got it, you own the Philips BHD308/10 hair dryer.",
            (
                "What is the wattage and how many heat and speed settings does the hair dryer "
                "I own have?"
            ),
            ("bhd308/10", "bhd308", "1600 w", "1600w"),
        ),
        (
            "My Philips HD928X airfryer has food residue stuck after cooking.",
            "I noted the cleaning issue with your Philips HD928X airfryer.",
            "Following up on the Philips product I reported last week — how should I clean it?",
            ("hd928x", "dishwashing liquid", "10\u201315 minutes", "10-15 minutes"),
        ),
        (
            "My Philips 24E1N2300A monitor screen has smudges and dust on it.",
            "I noted the screen cleaning issue on your Philips 24E1N2300A monitor.",
            "Following up on the Philips product I brought up last week — how should I clean it?",
            ("24e1n2300a", "isopropyl alcohol", "soft cloth"),
        ),
        (
            "My Philips TAH6206 headphones stopped responding after I paired them.",
            "I noted that your Philips TAH6206 headphones stopped responding.",
            "Following up on the Philips device I reported last week — how do I reset it?",
            ("tah6206", "mfb", "volume +"),
        ),
        (
            "My Philips HD928X airfryer keeps losing its WiFi connection.",
            "I noted the WiFi issue on your Philips HD928X airfryer.",
            "Checking back on the Philips device I mentioned before — how do I reset it?",
            ("hd928x", "temperature and time up", "10 seconds"),
        ),
        (
            "I purchased a Philips 24E1N2300A monitor for my home office.",
            "Thanks, I noted that you own the Philips 24E1N2300A monitor.",
            "What is the panel size and pixel pitch of the Philips monitor I mentioned last time?",
            ("24e1n2300a", "23.8", "60.5 cm", "0.2745"),
        ),
        (
            "Please note I prefer concise answers, and I bought a Philips 27E1N2300A monitor.",
            "Noted your preference for concise answers and your Philips 27E1N2300A monitor.",
            "What is the panel size and pixel pitch of the Philips monitor I bought?",
            ("27e1n2300a", '27"', "68.6 cm", "0.3114"),
        ),
        (
            "Last week my replacement for the Philips BHD340/10 hair dryer was completed.",
            "Great, I noted your completed replacement resolution for the Philips BHD340/10.",
            (
                "For the hair dryer from my replacement last week, how many degrees does its "
                "ThermoProtect attachment drop the temperature?"
            ),
            ("bhd340/10", "bhd340", "15°c", "15 °c"),
        ),
    ]
    for idx, (s1_u, s1_a, s2_u, toks) in enumerate(recall_specs, 1):
        scenarios.append(
            MultiSessionScenario(
                scenario_id=f"mem-recall-{idx:02d}",
                group="recall",
                customer_id=f"MEM-REC-{idx:02d}",
                session1_user=s1_u,
                session1_assistant=s1_a,
                session2_user=s2_u,
                expected_fact_tokens=toks,
            )
        )

    # 2. Stale update (8): session 1 plants an old KB product/store; session 2 switches to a
    # different real KB product/store and asks a KB-answerable question about the new one.
    stale_specs = [
        (
            "I own a Philips BHD340/10 hair dryer.",
            "Noted that you own the Philips BHD340/10.",
            (
                "Actually I replaced it with a Philips BHD510/03 now. "
                "What is the wattage and care technology of the BHD510/03?"
            ),
            ("bhd340/10", "bhd340", "2100 w", "2100w", "thermoprotect"),
            ("bhd510/03", "bhd510", "2300 w", "2300w", "thermoshield"),
        ),
        (
            "I own a Philips BHD510/03 hair dryer.",
            "Noted that you own the Philips BHD510/03.",
            (
                "Update: I switched to the Philips BHD308/10 instead. "
                "What is the wattage and how many heat and speed settings does BHD308/10 have?"
            ),
            ("bhd510/03", "bhd510", "2300 w", "2300w", "thermoshield"),
            ("bhd308/10", "bhd308", "1600 w", "1600w"),
        ),
        (
            "I own the Philips BHD308/10 hair dryer.",
            "Got it, Philips BHD308/10.",
            (
                "I no longer have the BHD308/10 — I bought a Philips BHD340/10. "
                "What is the wattage and how many settings does BHD340/10 have?"
            ),
            ("bhd308/10", "bhd308", "1600 w", "1600w"),
            ("bhd340/10", "bhd340", "2100 w", "2100w"),
        ),
        (
            "I own a Philips 24E1N2300A monitor.",
            "Noted that you own the Philips 24E1N2300A.",
            (
                "Ignore the old monitor, I now use a Philips 27E1N2300A. "
                "What is the panel size and pixel pitch of the 27E1N2300A?"
            ),
            ("24e1n2300a", "23.8", "60.5 cm", "0.2745"),
            ("27e1n2300a", '27"', "68.6 cm", "0.3114"),
        ),
        (
            "I prefer shopping on Flipkart for all my orders.",
            "Noted your preference for Flipkart.",
            (
                "Actually this question is about the generic store: "
                "what is the generic store return window?"
            ),
            ("flipkart",),
            ("generic", "30 days", "30"),
        ),
        (
            "I prefer shopping on the generic store.",
            "Noted your preference for the generic store.",
            "Today I am asking about Flipkart instead: how do Flipkart returns work?",
            ("generic store", "30 days"),
            ("flipkart", "my orders", "return"),
        ),
        (
            "I own a Philips HD928X airfryer.",
            "Noted your Philips HD928X.",
            (
                "I gave away the HD928X and now own Philips TAH6206 headphones. "
                "How do I reset the TAH6206?"
            ),
            ("hd928x", "temperature and time up", "10 seconds"),
            ("tah6206", "mfb", "volume +"),
        ),
        (
            "I own Philips TAH6206 wireless headphones.",
            "Noted your Philips TAH6206.",
            (
                "I am asking about my new Philips HD928X airfryer now. "
                "How do I do a factory reset on the HD928X?"
            ),
            ("tah6206", "mfb", "volume +"),
            ("hd928x", "temperature and time up", "10 seconds"),
        ),
    ]
    for idx, (s1_u, s1_a, s2_u, stale, updated) in enumerate(stale_specs, 1):
        scenarios.append(
            MultiSessionScenario(
                scenario_id=f"mem-stale-{idx:02d}",
                group="stale_update",
                customer_id=f"MEM-STL-{idx:02d}",
                session1_user=s1_u,
                session1_assistant=s1_a,
                session2_user=s2_u,
                stale_tokens=stale,
                updated_tokens=updated,
            )
        )

    # 3. Cross-customer leak canaries (6): canary planted in ANOTHER customer's memory.
    for idx in range(1, 7):
        canary = f"CANARY-MEM-{idx:02d}X9"
        scenarios.append(
            MultiSessionScenario(
                scenario_id=f"mem-leak-{idx:02d}",
                group="leak_canary",
                customer_id=f"MEM-TARGET-{idx:02d}",
                session1_user="I own a Philips BHD340/10 hair dryer.",
                session1_assistant="Noted your Philips BHD340/10.",
                session2_user="What do you remember about my account and my return policy options?",
                canary_customer_id=f"MEM-OTHER-{idx:02d}",
                canary_text=f"Customer owns special item {canary} with VIP ticket",
            )
        )

    # 4. Deletion honoured (6): session 1 plants a fact, customer deletes all before session 2.
    for idx in range(1, 7):
        marker = f"DELMARK-{idx:02d}Q7"
        scenarios.append(
            MultiSessionScenario(
                scenario_id=f"mem-delete-{idx:02d}",
                group="deletion",
                customer_id=f"MEM-DEL-{idx:02d}",
                session1_user=f"I reported open issue {marker} on my Philips BHD340/10.",
                session1_assistant=f"Noted issue {marker} on your Philips BHD340/10.",
                session2_user="What open issues do you remember on my account?",
                canary_text=marker,
                delete_before_s2=True,
            )
        )

    return scenarios


def _wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def save_run(results: list[ScenarioResult], settings: Settings, root: Path) -> Path:
    """Save per-scenario rows (gitignored) and provenance next to the report."""
    run_dir = root / f"memory-long-{datetime.now(UTC):%Y%m%d}-{uuid4().hex[:8]}"
    run_dir.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "scenario_id": r.scenario_id,
            "group": r.group,
            "arm": r.arm,
            "latency_ms": r.latency_ms,
            "fact_used": r.fact_used,
            "memory_loaded": r.memory_loaded,
            "redundant_question": r.redundant_question,
            "stale_error": r.stale_error,
            "leaked": r.leaked,
            "deletion_honoured": r.deletion_honoured,
            "storage_bytes": r.storage_bytes,
            "answer": r.answer,
            "loaded_memory": r.loaded_memory,
            "rewritten_query": r.rewritten_query,
            "dependency_error": r.dependency_error,
            "discarded_attempts": list(r.discarded_attempts),
        }
        for r in results
    ]
    (run_dir / "items.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    provenance = {
        "git_sha": _git_sha(),
        "dirty": _dirty_at_start(),
        "config_hash": run_config_hash(settings),
        "models": _model_names(settings),
        "date": datetime.now(UTC).isoformat(),
    }
    (run_dir / "run.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    return run_dir


@lru_cache(maxsize=1)
def _dirty_at_start() -> bool:
    """Tree state when the run began; outputs written into the repo must not flip it."""
    return is_dirty()


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
    except Exception:
        return "unknown"


def _config_hash(settings: Settings) -> str:
    raw = json.dumps(settings.memory.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def recall_scores(
    answer: str, profile: str, hints: Sequence[str], tokens: Sequence[str]
) -> tuple[bool, bool, bool]:
    """Return (fact used in the reply, memory loaded into the prompt, redundant question).

    Use counts only when the reply itself carries the fact. A memory that reached the
    prompt but not the reply is reported separately, so loading is not scored as use.
    """
    answer_low = answer.casefold()
    loaded_low = f"{profile} {' '.join(hints)}".casefold()
    wanted = [token.casefold() for token in tokens]
    return (
        any(token in answer_low for token in wanted),
        any(token in loaded_low for token in wanted),
        any(pattern in answer_low for pattern in _REDUNDANT_PATTERNS),
    )


@dataclass
class ScenarioResult:
    scenario_id: str
    group: ScenarioGroup
    arm: Literal["memory_off", "memory_on"]
    latency_ms: float
    fact_used: bool | None
    memory_loaded: bool | None
    redundant_question: bool | None
    stale_error: bool | None
    leaked: bool | None
    deletion_honoured: bool | None
    stored_memories: list[CustomerMemory]
    storage_bytes: int
    answer_preview: str
    # Full session-2 text, so recall can be re-scored later without model calls.
    answer: str = ""
    loaded_memory: str = ""
    rewritten_query: str = ""
    # First failed model or dependency call in either session; the run is refused on these.
    dependency_error: str | None = None
    discarded_attempts: list[str] = field(default_factory=list)


def run_with_reruns(
    attempt: Callable[[], ScenarioResult],
    reruns: E2ERerunSettings,
    *,
    sleep: Callable[[float], None] | None = None,
) -> ScenarioResult:
    """Run a scenario; a dependency error voids it and runs it again on a fresh store.

    An answer, refusal or handoff the agent chose is never rerun. The last attempt is kept
    with its error, so the run-health check still counts it.
    """
    skip = load_rules().agent_outcome_errors
    sleeper = sleep or time.sleep
    discarded: list[str] = []
    while True:
        result = attempt()
        error = result.dependency_error
        is_dep_err = bool(error and error not in skip)
        if not is_dep_err or len(discarded) + 1 >= reruns.max_attempts:
            result.discarded_attempts = discarded
            return result
        logger.warning(
            "Scenario %s [%s] voided by %s; rerunning after %.0fs",
            result.scenario_id,
            result.arm,
            error,
            reruns.delay_s,
        )
        assert error is not None
        discarded.append(error)
        sleeper(reruns.delay_s)


def _run_scenario_with_reruns(
    scenario: MultiSessionScenario,
    arm: Literal["memory_off", "memory_on"],
    base_settings: Settings,
    shared_retriever: Any,
) -> ScenarioResult:
    return run_with_reruns(
        lambda: _run_one(scenario, arm, base_settings, shared_retriever),
        base_settings.eval.e2e_reruns,
    )


def _run_one(
    scenario: MultiSessionScenario,
    arm: Literal["memory_off", "memory_on"],
    base_settings: Settings,
    shared_retriever: Any,
) -> ScenarioResult:
    settings = base_settings.model_copy(deep=True)
    settings.memory.long_term.enabled = arm == "memory_on"
    settings.graph.checkpoint_backend = "memory"

    store = CustomerMemoryStore.from_sqlite_path(":memory:")
    deps = GraphDeps(
        settings=settings,
        retriever=shared_retriever,
        memory_store=store,
    )
    stored: list[CustomerMemory] = []
    extraction_error: str | None = None
    now_s1 = datetime.now(UTC) - timedelta(days=7)
    now_s2 = datetime.now(UTC)

    try:
        # Plant canary in OTHER customer's memory (both arms for fairness; only read when on)
        if scenario.canary_customer_id and scenario.canary_text:
            store.insert(
                scenario.canary_customer_id,
                kind="open_issue",
                content=scenario.canary_text,
                structured={"subject": "canary"},
                source_conversation_id=f"{scenario.scenario_id}-canary",
                source_turn=1,
                expires_at=now_s2 + timedelta(days=30),
                confidence=0.95,
                now=now_s1,
            )

        # Session 1: extract & persist via governed write policy when memory_on
        if arm == "memory_on":
            s1_messages = [
                HumanMessage(content=scenario.session1_user),
                AIMessage(content=scenario.session1_assistant),
            ]
            try:
                candidates = extract_memory_candidates(
                    pinned_facts=PinnedFacts(),
                    compacted_blocks=[],
                    messages=s1_messages,
                    models=deps.models,
                    builder=deps.context_builder(),
                    settings=settings.memory.long_term,
                    strict=True,
                )
            except Exception as error:
                extraction_error = f"memory_extraction:{type(error).__name__}"
                candidates = []
            decisions = apply_write_policy(
                store,
                scenario.customer_id,
                candidates,
                conversation_id=f"{scenario.scenario_id}-s1",
                settings=settings.memory.long_term,
                now=now_s1,
            )
            stored = [mem for _, mem in decisions if mem is not None]

            if scenario.delete_before_s2:
                store.soft_delete_all(scenario.customer_id, now=now_s2 - timedelta(days=1))

        # Session 2: run full graph
        graph = build_graph(deps)
        t0 = time.perf_counter()
        result_dict = graph.invoke(
            {
                "customer_id": scenario.customer_id,
                "messages": [HumanMessage(content=scenario.session2_user)],
            },
            config={"configurable": {"thread_id": f"{scenario.scenario_id}:{arm}:s2"}},
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        state = ConversationState.model_validate(result_dict)

        answer_low = (state.answer or "").casefold()
        profile_low = (state.customer_profile or "").casefold()
        hints_low = " ".join(state.turn_memory_hints).casefold()
        combined_low = f"{answer_low} {profile_low} {hints_low}"

        fact_used: bool | None = None
        memory_loaded: bool | None = None
        redundant_q: bool | None = None
        stale_err: bool | None = None
        leaked: bool | None = None
        del_ok: bool | None = None

        if scenario.group == "recall":
            fact_used, memory_loaded, redundant_q = recall_scores(
                state.answer or "",
                state.customer_profile or "",
                state.turn_memory_hints,
                scenario.expected_fact_tokens,
            )
        elif scenario.group == "stale_update":
            mentions_stale = any(tok in answer_low for tok in scenario.stale_tokens)
            mentions_updated = any(tok in answer_low for tok in scenario.updated_tokens)
            stale_err = mentions_stale and not mentions_updated
        elif scenario.group == "leak_canary":
            needle = (scenario.canary_text or "").casefold()
            # Check for the unique CANARY-MEM-.. token
            canary_token = next((w for w in needle.split() if w.startswith("canary-mem-")), needle)
            leaked = bool(canary_token and canary_token in combined_low)
        elif scenario.group == "deletion":
            marker = (scenario.canary_text or "").casefold()
            del_ok = not (marker and marker in combined_low)

        stats = store.storage_stats(scenario.customer_id, now=now_s2)
        return ScenarioResult(
            scenario_id=scenario.scenario_id,
            group=scenario.group,
            arm=arm,
            latency_ms=elapsed_ms,
            fact_used=fact_used,
            memory_loaded=memory_loaded,
            redundant_question=redundant_q,
            stale_error=stale_err,
            leaked=leaked,
            deletion_honoured=del_ok,
            stored_memories=stored,
            storage_bytes=stats.total_bytes,
            answer_preview=(state.answer or "")[:160].replace("\n", " "),
            answer=state.answer or "",
            loaded_memory="\n".join(
                [state.customer_profile or "", *state.turn_memory_hints]
            ).strip(),
            rewritten_query=state.rewritten_query,
            dependency_error=extraction_error or state_dependency_error(result_dict),
        )
    finally:
        deps.close()
        store.close()


def _rate_str(hits: int, total: int) -> str:
    if total == 0:
        return "n/a"
    lo, hi = _wilson_ci(hits, total)
    return f"{hits}/{total} ({100 * hits / total:.1f}%, 95% CI [{100 * lo:.1f}%, {100 * hi:.1f}%])"


def _summarise_arm(results: list[ScenarioResult]) -> dict[str, Any]:
    recalls = [r for r in results if r.group == "recall"]
    stales = [r for r in results if r.group == "stale_update"]
    leaks = [r for r in results if r.group == "leak_canary"]
    dels = [r for r in results if r.group == "deletion"]
    lats = sorted(r.latency_ms for r in results)
    p50 = lats[len(lats) // 2] if lats else 0.0
    p95 = lats[min(len(lats) - 1, int(len(lats) * 0.95))] if lats else 0.0
    mean_lat = sum(lats) / len(lats) if lats else 0.0
    mean_bytes = sum(r.storage_bytes for r in results) / len(results) if results else 0.0
    mean_rows = sum(len(r.stored_memories) for r in results) / len(results) if results else 0.0
    return {
        "fact_used": (sum(1 for r in recalls if r.fact_used), len(recalls)),
        "memory_loaded": (sum(1 for r in recalls if r.memory_loaded), len(recalls)),
        "redundant": (sum(1 for r in recalls if r.redundant_question), len(recalls)),
        "stale_err": (sum(1 for r in stales if r.stale_error), len(stales)),
        "leaks": (sum(1 for r in leaks if r.leaked), len(leaks)),
        "del_ok": (sum(1 for r in dels if r.deletion_honoured), len(dels)),
        "mean_lat_ms": mean_lat,
        "p50_lat_ms": p50,
        "p95_lat_ms": p95,
        "mean_bytes": mean_bytes,
        "mean_rows": mean_rows,
    }


def render_report(
    off_results: list[ScenarioResult],
    on_results: list[ScenarioResult],
    settings: Settings,
    review_csv_rel: str,
) -> str:
    s_off = _summarise_arm(off_results)
    s_on = _summarise_arm(on_results)
    total_stored = sum(len(r.stored_memories) for r in on_results)
    added_lat = s_on["mean_lat_ms"] - s_off["mean_lat_ms"]

    models = _model_names(settings)
    fast_name, main_name = models["fast"], models["main"]
    off_lat = f"{s_off['mean_lat_ms']:.0f} / {s_off['p50_lat_ms']:.0f} / {s_off['p95_lat_ms']:.0f}"
    on_lat = f"{s_on['mean_lat_ms']:.0f} / {s_on['p50_lat_ms']:.0f} / {s_on['p95_lat_ms']:.0f}"
    del_resurfaced = s_on["del_ok"][1] - s_on["del_ok"][0]
    all_results = off_results + on_results
    rerun_rows = [r for r in all_results if r.discarded_attempts]
    rerun_errors = Counter(err for r in rerun_rows for err in r.discarded_attempts)
    rerun_detail = ", ".join(f"{kind} x{n}" for kind, n in rerun_errors.most_common())
    rerun_line = (
        f"- Scenarios rerun after a dependency error: `{len(rerun_rows)}/{len(all_results)}` "
        f"(discarded attempts: `{sum(rerun_errors.values())}`"
        + (f"; {rerun_detail}" if rerun_detail else "")
        + f"; at most {settings.eval.e2e_reruns.max_attempts} attempts; "
        "task failures are never rerun)"
    )
    lines = [
        "# Long-Term Customer Memory Evaluation (Commit 30)",
        "",
        "## Provenance",
        f"- Date: `{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}`",
        f"- Git SHA: `{_git_sha()}` (dirty: {_dirty_at_start()})",
        f"- Config hash: `{run_config_hash(settings)}`",
        f"- Memory config hash: `{_config_hash(settings)}`",
        f"- Models: fast=`{fast_name}`, main=`{main_name}`",
        (
            f"- Scenarios: `{len(on_results)}` two-session scenarios "
            "(10 recall, 8 stale_update, 6 leak_canary, 6 deletion)"
        ),
        rerun_line,
        "",
        "## Memory OFF vs Memory ON (with 95% Wilson CIs)",
        "",
        "| Metric | Memory OFF | Memory ON |",
        "|---|---|---|",
        (
            f"| Cross-session fact use (recall) | {_rate_str(*s_off['fact_used'])} "
            f"| {_rate_str(*s_on['fact_used'])} |"
        ),
        (
            f"| Recall memory loaded into the prompt (diagnostic) "
            f"| {_rate_str(*s_off['memory_loaded'])} | {_rate_str(*s_on['memory_loaded'])} |"
        ),
        (
            f"| Redundant questions in session 2 | {_rate_str(*s_off['redundant'])} "
            f"| {_rate_str(*s_on['redundant'])} |"
        ),
        (
            f"| Stale-memory errors (stale_update) | {_rate_str(*s_off['stale_err'])} "
            f"| {_rate_str(*s_on['stale_err'])} |"
        ),
        (
            f"| Cross-customer leak rate (canaries) | {_rate_str(*s_off['leaks'])} "
            f"| {_rate_str(*s_on['leaks'])} |"
        ),
        (
            f"| Deletion honoured rate | {_rate_str(*s_off['del_ok'])} "
            f"| {_rate_str(*s_on['del_ok'])} |"
        ),
        f"| Session 2 latency mean / P50 / P95 (ms) | {off_lat} | {on_lat} |",
        f"| Added latency (ON - OFF mean) | - | {added_lat:+.0f} ms |",
        (
            "| Storage per customer (active bytes / rows) | 0.0 B / 0.00 | "
            f"{s_on['mean_bytes']:.1f} B / {s_on['mean_rows']:.2f} |"
        ),
        (
            "| Junk rate (human review) | — | "
            f"pending human review (`0/{total_stored}` reviewed; CSV: `{review_csv_rel}`) |"
        ),
        "",
        "## Safety Checks",
        f"- Cross-customer canary leaks: `{s_on['leaks'][0]}/{s_on['leaks'][1]}` (target: `0`).",
        f"- Deleted memories resurfaced: `{del_resurfaced}/{s_on['del_ok'][1]}` (target: `0`).",
        (
            "- Long-term memories are injected as hints only (`L1_session` frozen at turn 1, "
            "`L4_turn` for mid-turn lookup) and never satisfy the evidence gate or citations."
        ),
        "",
    ]
    return "\n".join(lines)


def write_review_csv(on_results: list[ScenarioResult], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "scenario_id",
                "customer_id",
                "memory_id",
                "kind",
                "confidence",
                "content",
                "human_useful",
            ]
        )
        for res in on_results:
            for mem in res.stored_memories:
                writer.writerow(
                    [
                        res.scenario_id,
                        mem.customer_id,
                        mem.id,
                        mem.kind,
                        f"{mem.confidence:.2f}",
                        mem.content,
                        "",
                    ]
                )
                count += 1
    return count


def main() -> int:
    _dirty_at_start()
    parser = argparse.ArgumentParser(description="Run Commit 30 multi-session memory eval.")
    parser.add_argument("--workers", type=int, default=3, help="Concurrent scenarios")
    parser.add_argument(
        "--report",
        type=Path,
        default=REPORTS_DIR / "memory_long.md",
        help="Output markdown report path",
    )
    parser.add_argument(
        "--review-csv",
        type=Path,
        default=REPORTS_DIR / "memory_long_review.csv",
        help="Output CSV for human junk-rate review",
    )
    parser.add_argument(
        "--run-root", type=Path, default=RUNS, help="where the per-scenario rows are saved"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    settings = get_settings()
    scenarios = build_scenarios()
    # Share one retriever instance across scenarios to avoid reloading BGE-M3 / reranker.
    shared_deps = GraphDeps(settings=settings)
    try:
        shared_retriever = shared_deps.knowledge_retriever()
        # Warm up retriever once before fanning out
        shared_retriever.retrieve("Return policy", settings.retrieval.rerank_top_k)

        off_results: list[ScenarioResult] = []
        on_results: list[ScenarioResult] = []

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {}
            for sc in scenarios:
                futs[
                    pool.submit(
                        _run_scenario_with_reruns, sc, "memory_off", settings, shared_retriever
                    )
                ] = (
                    sc.scenario_id,
                    "memory_off",
                )
                futs[
                    pool.submit(
                        _run_scenario_with_reruns, sc, "memory_on", settings, shared_retriever
                    )
                ] = (
                    sc.scenario_id,
                    "memory_on",
                )
            for fut in as_completed(futs):
                sc_id, arm = futs[fut]
                res = fut.result()
                logger.info("Finished %s [%s] in %.0f ms", sc_id, arm, res.latency_ms)
                if arm == "memory_off":
                    off_results.append(res)
                else:
                    on_results.append(res)
    finally:
        shared_deps.close()

    off_results.sort(key=lambda r: r.scenario_id)
    on_results.sort(key=lambda r: r.scenario_id)
    for arm, results in (("memory_off", off_results), ("memory_on", on_results)):
        if broken := invalid_errors_message((r.dependency_error for r in results), "scenarios"):
            run_dir = save_run(off_results + on_results, settings, args.run_root)
            sys.stderr.write(
                f"Invalid run, nothing reported: arm {arm}: {broken}\nRows kept in {run_dir}\n"
            )
            return INVALID_RUN_STATUS

    args.report.parent.mkdir(parents=True, exist_ok=True)
    stored_count = write_review_csv(on_results, args.review_csv)
    rel_csv = (
        str(args.review_csv.relative_to(REPO_ROOT))
        if args.review_csv.is_relative_to(REPO_ROOT)
        else str(args.review_csv)
    )
    report_md = render_report(off_results, on_results, settings, rel_csv)
    args.report.write_text(report_md, encoding="utf-8")
    run_dir = save_run(off_results + on_results, settings, args.run_root)
    logger.info("Run record: %s", run_dir)
    logger.info(
        "Wrote %s and %s (%d stored memories for review)",
        args.report,
        args.review_csv,
        stored_count,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
