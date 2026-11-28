"""Simulator chats voided by a dependency error run again; task failures never do."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from eval.run_health import invalid_transcripts_message
from eval.sim import run as sim_run
from eval.sim.models import ConversationTranscript, SimTurn
from eval.sim.report import _rerun_line

from support_agent.config import get_settings
from test_sim import _sample_scenario


def _chat(error: str | None = None, *, reply: str = "ORD-000009 is on its way.") -> Any:
    return ConversationTranscript(
        scenario_id="sim-test-1",
        category="topic_switch",
        customer_id="CUST-0001",
        turns=[
            SimTurn(turn_index=1, user_message="hi", agent_message=reply, dependency_error=error)
        ],
    )


def _run(
    monkeypatch: pytest.MonkeyPatch,
    attempts: list[ConversationTranscript | Exception],
    max_attempts: int = 3,
) -> tuple[ConversationTranscript, int]:
    calls = 0

    async def fake_chat(*_args: Any, **_kwargs: Any) -> ConversationTranscript:
        nonlocal calls
        calls += 1
        outcome = attempts[calls - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(sim_run, "run_scenario_over_api", fake_chat)
    monkeypatch.setattr(sim_run, "refund_request_ids", lambda _service: set())
    monkeypatch.setattr(sim_run, "drop_refund_requests", lambda _service, _ids: 0)
    chat = sim_run._run_chat(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        _sample_scenario(),
        0,
        None,  # type: ignore[arg-type]
        max_attempts=max_attempts,
    )
    return asyncio.run(chat), calls


def test_a_chat_voided_by_a_provider_drop_runs_again(monkeypatch: pytest.MonkeyPatch) -> None:
    # 2026-11-28: provider connection errors in 8 of 90 chats voided a 74-minute run.
    chat, calls = _run(monkeypatch, [_chat("OpenAIConnectionError"), _chat()])
    assert calls == 2
    assert chat.discarded_attempts == ["OpenAIConnectionError"]
    assert invalid_transcripts_message([chat]) is None


def test_a_failed_task_is_never_rerun(monkeypatch: pytest.MonkeyPatch) -> None:
    wrong = _chat(reply="I cannot find that order.")  # the task fails; no dependency error
    chat, calls = _run(monkeypatch, [wrong, _chat()])
    assert calls == 1 and chat.discarded_attempts == []
    assert chat.turns[0].agent_message == "I cannot find that order."
    # An error the agent raises itself is an outcome, not an outage, so it stays too.
    overflow, calls = _run(monkeypatch, [_chat("ContextOverflow"), _chat()])
    assert calls == 1 and overflow.discarded_attempts == []


def test_a_chat_that_keeps_failing_stops_at_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    down = [_chat("OpenAIConnectionError") for _ in range(4)]
    chat, calls = _run(monkeypatch, down, max_attempts=3)
    assert calls == 3
    assert chat.discarded_attempts == ["OpenAIConnectionError"] * 2
    # The last attempt keeps its error, so the run-health guard still refuses the run.
    assert invalid_transcripts_message([chat]) is not None


def test_the_report_states_how_many_chats_were_rerun() -> None:
    assert get_settings().eval.sim.max_chat_attempts >= 2
    line = _rerun_line([[], ["OpenAIConnectionError"], ["APIError", "OpenAIConnectionError"]], 3)
    assert "rerun after a dependency error: 2/3" in line
    assert "discarded attempts: 3" in line
    assert "OpenAIConnectionError x2" in line and "task failures are never rerun" in line
    assert "rerun after a dependency error: 0/2 (discarded attempts: 0; none" in _rerun_line(
        [[], []], 3
    )


def test_a_simulated_customer_that_cannot_connect_voids_the_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 2026-11-28: the simulator's own retries ran out during an outage and crashed the run.
    import httpx

    drop = httpx.ConnectError("EOF occurred in violation of protocol")
    chat, calls = _run(monkeypatch, [drop, _chat()])
    assert calls == 2 and chat.discarded_attempts == ["simulator:ConnectError"]
    # A bug is not an outage: it stops the run at once.
    with pytest.raises(ValueError):
        _run(monkeypatch, [ValueError("bad scenario"), _chat()])
    # On the last attempt the drop is raised, so the run ends with no report.
    with pytest.raises(httpx.ConnectError):
        _run(monkeypatch, [drop, drop], max_attempts=2)
    assert get_settings().eval.sim.chat_rerun_delay_s > 0


def test_an_order_store_answer_is_an_outcome_not_an_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 2026-11-29 dev sim-058: a customer asked for another customer's order; the guarded
    # order call recorded OrderNotFound, so the chat was rerun twice and the run refused.
    for answer in ("OrderNotFound", "InvalidRefundRequest", "RefundAlreadyPending"):
        chat, calls = _run(monkeypatch, [_chat(answer), _chat()])
        assert calls == 1 and chat.discarded_attempts == []
        assert invalid_transcripts_message([chat]) is None
    outage = [_chat("OpenAIConnectionError")]
    assert invalid_transcripts_message(outage) is not None
