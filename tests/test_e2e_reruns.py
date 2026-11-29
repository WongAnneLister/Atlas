"""An e2e item voided by a dependency error runs again; the agent's own outcomes never do."""

from __future__ import annotations

from typing import Any

from eval.e2e_diagnostics import diagnostic_lines
from eval.e2e_eval import collect_with_reruns
from eval.e2e_records import E2ERecord

from support_agent.config import E2ERerunSettings, get_settings
from test_eval_tools import eval_item

ITEM = eval_item("one")
RERUNS = E2ERerunSettings(max_attempts=3, delay_s=0)


def _row(**fields: Any) -> E2ERecord:
    return E2ERecord(item=ITEM, latency_full_answer_s=1, **fields)


DROPPED = {"answer_error_type": "OpenAIConnectionError", "handoff_reason": "dependency_unavailable"}


def _collect(
    outcomes: list[E2ERecord], reruns: E2ERerunSettings = RERUNS
) -> tuple[E2ERecord, list[str]]:
    threads: list[str] = []

    def attempt(thread: str) -> E2ERecord:
        threads.append(thread)
        return outcomes[len(threads) - 1]

    record = collect_with_reruns(ITEM, attempt, "dev:one", reruns, sleep=lambda _s: None)
    return record, threads


def test_an_item_voided_by_a_connection_drop_runs_again_on_a_fresh_thread() -> None:
    # 2026-11-29: official-API connection drops voided 10/150 and 8/150 dev items in two
    # runs of the output-guard check, and the run-health guard refused both.
    record, threads = _collect([_row(**DROPPED), _row(accepted=True, answer="Thirty days.")])
    assert threads == ["dev:one", "dev:one:rerun1"]
    assert record.accepted and record.discarded_attempts == ["OpenAIConnectionError"]


def test_the_agents_own_outcomes_are_never_rerun() -> None:
    refusal = _row(handoff_reason="low_evidence")
    record, threads = _collect([refusal, _row(accepted=True)])
    assert threads == ["dev:one"] and record.discarded_attempts == []
    overflow = _row(answer_error_type="ContextOverflow", handoff_reason="low_grounding")
    record, threads = _collect([overflow, _row(accepted=True)])
    assert threads == ["dev:one"] and record.discarded_attempts == []


def test_an_item_that_keeps_failing_stops_at_the_cap_and_is_reported() -> None:
    record, threads = _collect([_row(**DROPPED)] * 3)
    assert len(threads) == 3
    assert record.answer_error_type == "OpenAIConnectionError"  # the guard still counts it
    assert record.discarded_attempts == ["OpenAIConnectionError"] * 2
    lines = "\n".join(diagnostic_lines([record]))
    assert "| Rerun after a dependency error (attempts discarded) | 1 |" in lines
    assert get_settings().eval.e2e_reruns.max_attempts >= 2
