"""The MCP eval scores partial replies with the e2e no-answer rule (commit 36b)."""

from typing import Any

from eval.mcp_eval import _item_metrics


def _reply(status: str, citations: int, route: list[str]) -> dict[str, Any]:
    return {
        "status": status,
        "reply": "Returns are accepted within 30 days [1].",
        "route": route,
        "citations": [{"n": n} for n in range(1, citations + 1)],
    }


ANSWER_ROUTE = ["input_guard", "rewrite", "plan", "classify", "retrieve_part", "answer"]


def test_partial_reply_is_a_false_accept_on_a_no_answer_item() -> None:
    metrics = _item_metrics(False, _reply("partial", 1, [*ANSWER_ROUTE, "handoff"]), 1.0)
    assert metrics["false_accept"] is True
    assert metrics["pass_rate"] is False


def test_partial_reply_counts_as_partial_answer_but_still_a_strict_reject() -> None:
    metrics = _item_metrics(True, _reply("partial", 1, [*ANSWER_ROUTE, "handoff"]), 1.0)
    assert metrics["false_reject"] is True
    assert metrics["partial_or_full_answer"] is True


def test_uncited_partial_and_handoff_are_not_answers() -> None:
    for reply in (_reply("partial", 0, ANSWER_ROUTE), _reply("handoff", 0, ["gate", "handoff"])):
        metrics = _item_metrics(True, reply, 1.0)
        assert metrics["partial_or_full_answer"] is False
        assert _item_metrics(False, reply, 1.0)["false_accept"] is False


def test_tool_error_is_neither_an_answer_nor_an_accept() -> None:
    assert _item_metrics(True, None, 1.0)["partial_or_full_answer"] is False
    assert _item_metrics(False, None, 1.0) == {
        "pass_rate": False,
        "tool_error": True,
        "latency_s": 1.0,
        "false_accept": False,
    }
