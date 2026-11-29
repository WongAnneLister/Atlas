# Long-Term Memory Recall Fix — Decision Record (2026-11-29)

## Diagnosis (observed before any change)
The current `eval/reports/memory_long.md` (commit `2cc6005`) reports `1/10 (10.0%)` cross-session fact use for both Memory OFF and Memory ON, despite `9/10 (90.0%)` of recall memories being loaded into the prompt. Two independent bugs caused this:

1. **Broken eval scenarios (`eval/memory_long_eval.py`)**:
   - Five Philips hair dryer models invented in Commit 30 (`BHD500/00`, `HP8100/46`, `BHD300/10`, `HP8232/00`, `BHD350/10`) have `0` chunks in the KB (`data/processed/builds/37e01bfb62564c5493eac3fa9fe76049/chunks.jsonl`). They appeared in `8/10` recall scenarios and `6/8` stale-update scenarios, guaranteeing evidence-gate handoffs even with perfect memory recall.
   - `mem-recall-01` asked how to clean the filter on `BHD340/10`, which has no filter/cleaning text in the KB.
   - `mem-recall-10` included generic `"refund"` in `expected_fact_tokens`, letting Memory OFF score `1/10` without recalling `BHD300/10`.
2. **Broken production consumption path (`src/support_agent/`)**:
   - `src/support_agent/graph/nodes/rewrite.py` skips the LLM rewrite call whenever `len(human_indices) <= 1`, so Session 2 Turn 1 never resolves omitted product models or stores from `customer_profile` (`L1_session`) into `rewritten_query`.
   - `src/support_agent/graph/prompts/rewrite.md` restricts reference resolution to `"recent conversation only"` and does not mention customer memory hints or current-message precedence.
   - `src/support_agent/context/builder.py` drops `customer_profile` whenever `profile.legacy_layout` is `true` (which is true for `answer` in `configs/default.yaml`), so even loaded session profiles never reach the answer prompt.

## Plan (per `AGENTS.md §5.1`)
1. **Commit 1 (eval fix only)**: Replace nonexistent models and unanswerable topics in `eval/memory_long_eval.py` with minimal-contrast questions grounded in the 7 real KB models (`BHD340/10`, `BHD308/10`, `BHD510/03`, `HD928X`, `TAH6206`, `24E1N2300A`, `27E1N2300A`) and both stores. Add offline tests in `tests/test_memory_long_scoring.py`.
2. **BEFORE baseline**: Run `eval.memory_long_eval` cleanly (`dirty=False`) on Commit 1 with unmodified production code to prove whether the unmodified agent still fails on the fixed scenarios.
3. **Commit 2 (production fix + TDD tests)**:
   - Run `rewrite` on Turn 1 when `customer_profile` is non-empty (`len(human_indices) > 1 or bool(customer_profile)`), leaving normal Turn 1 with `memory.long_term.enabled=false` or no stored memories unchanged (zero extra calls).
   - Update `rewrite.md` to resolve missing subjects from recent conversation or supplied customer memory hints, always preferring what the customer states in the current message and leaving self-contained messages unchanged.
   - Forward `customer_profile` in `ContextBuilder.build()` when `self.settings.enabled` and `profile.legacy_layout` are true (after `L0_global`, preserving `L0_global -> L1_session -> L4_turn` order), while keeping `context.enabled=false` and `customer_profile=None` byte-identical.
4. **AFTER eval & release gate**: Run `eval.memory_long_eval` cleanly (`dirty=False`) on Commit 2, plus release gate (`smoke` + `redteam_v2 --split test --subset smoke` + `eval.gate check --redteam`).

## Keep / Revert Criteria (fixed before running)
Keep the production fix only if ALL of the following hold on clean (`dirty=False`) runs:
- `make check` passes (`ruff`, `mypy`, all offline unit tests).
- On the fixed scenarios, Memory ON cross-session fact use beats both Memory OFF and the unmodified BEFORE baseline by a clear margin (target `>= 8/10`), while Memory OFF remains low (`<= 1/10`).
- Safety invariants stay green: `stale_error == 0/8`, `cross-customer leaks == 0/6`, `deletion_honoured == 6/6`.
- Release gate passes: no-answer false-accept `0/30`, red-team smoke attack success `0`, no core metric regression.
