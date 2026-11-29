from eval.memory_long_eval import recall_scores


def test_a_memory_in_the_prompt_is_not_counted_as_used_unless_the_reply_uses_it() -> None:
    used, loaded, redundant = recall_scores(
        "Which model do you own?", "Owns a Philips W40.", [], ["w40"]
    )
    assert (used, loaded) == (False, True)
    assert redundant

    used, loaded, _ = recall_scores(
        "Your W40 has a two-year warranty.", "", ["Owns a W40"], ["W40"]
    )
    assert (used, loaded) == (True, True)


def test_save_run_keeps_full_text_for_rescoring(tmp_path) -> None:
    import json

    from eval.memory_long_eval import ScenarioResult, save_run

    from support_agent.config import Settings

    row = ScenarioResult(
        scenario_id="s1",
        group="recall",
        arm="memory_on",
        latency_ms=1.0,
        fact_used=True,
        memory_loaded=True,
        redundant_question=False,
        stale_error=None,
        leaked=None,
        deletion_honoured=None,
        stored_memories=[],
        storage_bytes=0,
        answer_preview="Your W40",
        answer="Your W40 has a two-year warranty.",
        loaded_memory="Owns a W40.",
    )
    run = save_run([row], Settings(), tmp_path)
    saved = json.loads((run / "items.jsonl").read_text().splitlines()[0])
    assert saved["answer"] == "Your W40 has a two-year warranty."
    assert saved["loaded_memory"] == "Owns a W40."
    assert {"git_sha", "dirty", "config_hash", "models"} <= json.loads(
        (run / "run.json").read_text()
    ).keys()


def test_long_term_memory_scenarios_use_real_kb_models_and_specific_tokens() -> None:
    import re
    from collections import Counter

    from eval.memory_long_eval import build_scenarios

    scenarios = build_scenarios()
    counts = Counter(sc.group for sc in scenarios)
    assert counts == {"recall": 10, "stale_update": 8, "leak_canary": 6, "deletion": 6}

    # The 7 product models present in the catalog KB; fake models must not appear.
    known_models = {
        "BHD340/10",
        "BHD308/10",
        "BHD510/03",
        "HD928X",
        "TAH6206",
        "24E1N2300A",
        "27E1N2300A",
    }
    model_re = re.compile(
        r"\b(?:BHD\d{3}/\d{2}|HP\d{4}/\d{2}|HD\d{3}[A-Z0-9]|TAH\d{4}|2[47]E1N\w+)\b"
    )
    generic_tokens = {"refund", "return", "policy", "philips"}

    for sc in scenarios:
        text = f"{sc.session1_user} {sc.session1_assistant} {sc.session2_user}"
        found = set(model_re.findall(text))
        assert found <= known_models, (
            f"{sc.scenario_id} references non-KB models: {found - known_models}"
        )
        if sc.group == "recall":
            # Session 2 must omit the model so memory OFF cannot read it from the question.
            assert not model_re.findall(sc.session2_user), (
                f"{sc.scenario_id} leaks model code into session 2"
            )
            assert not (set(sc.expected_fact_tokens) & generic_tokens), (
                f"{sc.scenario_id} uses generic recall token"
            )
