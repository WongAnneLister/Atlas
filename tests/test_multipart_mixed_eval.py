"""Offline checks for the mixed operational + knowledge eval (commit 37)."""

from collections import Counter
from datetime import UTC, datetime

import pytest
from eval.multipart_mixed_eval import read_dataset, score
from eval.schema import MixedItem
from pydantic import ValidationError

from support_agent.graph.handoff import HandoffPayload, HandoffReason
from support_agent.graph.intents import Intent
from support_agent.graph.parts import QueryPart

KNOWLEDGE = "What is the generic store return window?"


def item(intent: str = "order_status", *, answerable: bool = True) -> MixedItem:
    operational = f"Where is my order ORD-000012? (as {intent})"
    return MixedItem.model_validate(
        {
            "id": "mx-dev-x",
            "split": "dev",
            "group": intent,
            "question": f"{operational} Also: {KNOWLEDGE}",
            "source": "eval_v1",
            "operational": {"text": operational, "intent": intent, "order_id": "ORD-000012"},
            "knowledge": {
                "text": KNOWLEDGE,
                "source_item_id": "q1",
                "answerable": answerable,
                "gold_sections": ["returns.a"] if answerable else [],
                "answer_points": ["30 days"] if answerable else [],
            },
            "knowledge_first": False,
        }
    )


def handoff(reason: HandoffReason, parts: list[QueryPart] | None = None) -> HandoffPayload:
    return HandoffPayload(
        reason=reason,
        conversation=[],
        rewritten_query="q",
        intent=None,
        parts=parts or [],
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_frozen_set_is_balanced_per_split_and_intent():
    items = read_dataset("all")
    assert len(items) == 60
    counts = Counter((row.split, row.group, row.knowledge.answerable) for row in items)
    assert set(counts.values()) == {2, 4}
    assert all(counts[split, intent, True] == 4 for split, intent, _ in counts)
    assert all(counts[split, intent, False] == 2 for split, intent, _ in counts)
    assert len({row.knowledge.source_item_id for row in items}) == len(items)


def test_item_rejects_a_question_that_is_not_its_two_parts():
    data = item().model_dump()
    data["question"] = "Something else entirely."
    with pytest.raises(ValidationError):
        MixedItem.model_validate(data)


def test_both_parts_handled_is_an_item_success():
    answered = QueryPart(
        text=KNOWLEDGE,
        intent=Intent.POLICY_QUESTION,
        answered=True,
        cited_section_ids=["returns.a"],
    )
    result = {
        "trace": ["retrieve_part", "answer", "operational_part", "tools", "output_guard"],
        "answer": "Returns take 30 days [1].\n\nOrder ORD-000012 is in transit.",
        "citations": [{"section_id": "returns.a"}],
        "parts": [answered],
        "handoff": None,
    }
    metrics, payload = score(item(), result)
    assert metrics == {
        "op_handled": True,
        "kn_correct": True,
        "item_success": True,
        "kn_silent_drop": False,
        "kn_answered_gold": True,
    }
    assert payload["cited_section_ids"] == ["returns.a"]


def test_dropped_knowledge_part_counts_as_a_silent_drop():
    result = {
        "trace": ["after_sales", "refund_identify", "refund_load"],
        "answer": "Your refund needs a human review.",
        "citations": [],
        "handoff": handoff(HandoffReason.POLICY_REQUIRES_HUMAN),
    }
    metrics, _ = score(item("refund_request"), result)
    assert metrics["op_handled"]
    assert metrics["kn_silent_drop"]
    assert not metrics["kn_correct"]


def test_no_answer_part_must_be_handed_off_by_name_and_never_cited():
    listed = QueryPart(text=KNOWLEDGE, intent=Intent.POLICY_QUESTION, handed_off=True)
    result = {
        "trace": ["complaint"],
        "answer": "Sorry.",
        "citations": [],
        "handoff": handoff(HandoffReason.COMPLAINT, [listed]),
    }
    metrics, _ = score(item("complaint", answerable=False), result)
    assert metrics["kn_correct"] and metrics["op_handled"]
    assert not metrics["kn_false_accept"]
    answered = QueryPart(
        text=KNOWLEDGE,
        intent=Intent.POLICY_QUESTION,
        answered=True,
        cited_section_ids=["returns.a"],
    )
    cited = {**result, "citations": [{"section_id": "returns.a"}], "parts": [answered]}
    metrics, _ = score(item("complaint", answerable=False), cited)
    assert metrics["kn_false_accept"] and not metrics["kn_correct"]


def test_refund_policy_citation_is_not_an_answer_to_the_knowledge_part():
    """Regression: the baseline counted the refund decision's own policy citation."""
    result = {
        "trace": ["refund_load", "refund_retrieve", "refund_decide", "refund_act"],
        "answer": "This order is outside the 30-day return window [1].",
        "citations": [{"section_id": "returns.a"}],
        "handoff": None,
    }
    for answerable in (True, False):
        metrics, _ = score(item("refund_request", answerable=answerable), result)
        assert metrics["op_handled"] and metrics["kn_silent_drop"]
        assert not metrics["kn_correct"]
        assert not metrics.get("kn_false_accept") and not metrics.get("kn_answered_gold")


def test_whole_message_knowledge_answer_cites_for_the_question():
    result = {
        "trace": ["tools", "tools_fallback", "retrieve", "gate", "answer", "output_guard"],
        "answer": "Returns take 30 days [1].",
        "citations": [{"section_id": "returns.a"}],
        "handoff": None,
    }
    metrics, _ = score(item(), result)
    assert metrics["kn_answered_gold"] and not metrics["op_handled"]


def test_whole_message_knowledge_handoff_lists_the_part_but_misses_the_order():
    result = {
        "trace": ["tools", "retrieve", "gate", "handoff"],
        "answer": "The sources don't cover your question.",
        "citations": [],
        "handoff": handoff(HandoffReason.INCOMPLETE_EVIDENCE),
    }
    metrics, _ = score(item(), result)
    assert not metrics["kn_silent_drop"]
    assert not metrics["op_handled"]


def test_a_run_over_the_dependency_error_budget_is_not_reported(tmp_path):
    from eval.multipart_mixed_eval import main
    from eval.run_health import INVALID_RUN_STATUS
    from eval.run_record import DatasetVersion, RunItem, RunManifest, write_run

    manifest = RunManifest(
        kind="multipart-mixed",
        split="dev",
        git_sha="abc",
        config_hash="h",
        models={},
        datasets={"multipart_mixed_v1": DatasetVersion(version="v1", sha256="s")},
        seed=None,
        dirty=False,
        started_at=datetime(2026, 12, 1, tzinfo=UTC),
        ended_at=None,
        cost_usd=None,
        cost_note=None,
        command=["eval-multipart-mixed"],
    )
    rows = [
        RunItem(id="a", metrics={"op_handled": True}, payload={"item": {}}),
        RunItem(
            id="b",
            metrics={"op_handled": True},
            handoff_reason="dependency_unavailable",
            payload={"item": {}},
        ),
    ]
    path = write_run(manifest, rows, root=tmp_path, suffix="x")
    report = tmp_path / "report.md"
    status = main(["--run-dir", str(path), "--report", str(report)])
    assert status == INVALID_RUN_STATUS
    assert not report.exists()
