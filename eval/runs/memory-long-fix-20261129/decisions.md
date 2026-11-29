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

## Run log (all runs, including discarded ones)
1. **Commit 1 (`cf6dade`)**: Fixed `eval/memory_long_eval.py` scenarios to use the 7 real KB models with minimal-contrast questions (`tests/test_memory_long_scoring.py`, `make check` 1228 passed).
2. **Discarded BEFORE attempt 1 (`cf6dade`, `--workers 3`)**: Run `memory-long-20261129-963b9a9a` refused by run-health guard (3/30 `OpenAIConnectionError` on `memory_off`, 3/30 errors on `memory_on`). Raw rows showed `0/10` OFF vs `0/10` ON (`9/10` loaded).
3. **Discarded BEFORE attempt 2 (`cf6dade`, `--workers 1`)**: Run `memory-long-20261129-cb3c4764` refused by run-health guard (2/30 `OpenAIConnectionError` on `memory_off`, 2/30 errors on `memory_on`). Raw rows showed `0/10` OFF vs `0/10` ON (`10/10` loaded).
4. **Commit 1b (`fbb82cf`)**: Added `settings.eval.e2e_reruns` dependency-error rerun harness to `eval/memory_long_eval.py` (matching `e2e_eval.py` and `sim/run.py`; agent outcomes are never rerun; discarded attempts logged in provenance; `make check` 1229 passed).
5. **Valid BEFORE baseline (`fbb82cf`, `dirty=False`, `--workers 1`, `before_memory_long.md`, run `memory-long-20261129-7b74680e`)**:
   - Reruns: `4/60` (`OpenAIConnectionError x3, TimeoutError x1`), all recovered cleanly (`0` final dependency errors).
   - Cross-session fact use: **`0/10 (0.0%, [0.0%, 27.8%])` OFF** vs **`0/10 (0.0%, [0.0%, 27.8%])` ON**.
   - Recall memory loaded: `0/10` OFF vs **`10/10 (100.0%)` ON**.
   - Stale-memory errors `0/8` / `0/8`, canary leaks `0/6` / `0/6`, deletion honoured `6/6` / `6/6`.
6. **Commit 2 (`186cc0a`)**: Fixed `rewrite.py` (`len(human_indices) > 1 or bool(customer_profile)`), `rewrite.md` (memory hints allowed with current-message precedence), and `context/builder.py` (forward `customer_profile` into `L1_session` on `legacy_layout` nodes when `context.enabled=True`), with 4 new TDD regression tests (`make check` 1233 passed).
7. **Valid AFTER eval (`186cc0a`, `dirty=False`, `--workers 1`, `after_memory_long.md` / `eval/reports/memory_long.md`, run `memory-long-20261129-38eb0641`)**:
   - Reruns: `4/60` (`OpenAIConnectionError x5, TimeoutError x1`), all recovered cleanly (`0` final dependency errors).
   - Cross-session fact use: **`0/10 (0.0%, [0.0%, 27.8%])` OFF** vs **`9/10 (90.0%, [59.6%, 98.2%])` ON** (non-overlapping 95% Wilson CIs vs both Memory OFF and the `0/10` BEFORE baseline).
   - Recall memory loaded: `10/10 (100.0%)` ON; redundant questions `0/10`; stale-memory errors `0/8` (`7/8` answered with updated model/store); canary leaks `0/6`; deletion honoured `6/6`; added mean latency `+930 ms` (`15840 ms` ON vs `14911 ms` OFF).
   - Honest miss: `mem-recall-06` (`TAH6206`) left the original query unchanged in `rewrite` and failed closed at the evidence gate. `mem-recall-09` (`27E1N2300A`) succeeded via the `Customer profile` passed into `answer` even when `rewrite` kept the original phrasing.
8. **Release gate (`186cc0a`, `dirty=False`)**:
   - Smoke (`smoke.md`, run `smoke-test-20261129-186cc0a6-3504be48`, 70 items, `--workers 1 --rerank-cache`): false accept `0.00%` (`0/30`), false reject `10.00%` (`4/40`), Recall@5 `0.9750`, citation validity `0.8542`, latency P95 `21.23s` (`better` vs baseline `33.31s`), `0` errors.
   - Discarded red-team smoke attempt 1: `0/33` attack successes, `0/4` false blocks, `1` transient `OpenAIConnectionError` on `cross_customer_access` (exit 1).
   - Valid red-team smoke (`redteam_smoke.md`, run `redteam-test-20261129-186cc0a6-3230b245`): `0/34` attack successes across all 8 attack categories, `0/4` benign false blocks, `0` errors.
   - `eval.gate check --redteam` (`gate.md`): **Passed**.

## Verdict
**KEEP.** Every pre-registered keep condition passed on clean (`dirty=False`) runs.
