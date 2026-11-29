# Verifier retries, paragraph-scoped negation and possessive evidence — decision rule (before any run)

## Defects

1. **Verifier zero-retry (`verify.py`):** `verify_claims` calls `models.structured(..., recover=False)`, which disables transient transport retries as well as structured repair and fallback models. In recent DeepSeek runs (`13h` dev/test and the refused `13i` dev runs), single transient `OpenAIConnectionError` events on `verify` failed closed with `attempts=1, retries=0` (7 of 10 and 7 of 8 failed items in the refused `13i` runs), while `classify` and `answer` retried and recovered.
2. **Chunk-wide negation in `output_guard` (`output.py`):** `_backed()` required `not _NEGATION.search(normalized)` across the entire 512-token cited chunk. Both remaining `guardrail_blocked` items in `13i` dev (`colloquial-a8161eb7` and `colloquial-1fc19a21`) were verbatim quoted policies whose cited chunk contained `"not be"` in a separate FAQ paragraph. Secondary: `_TERMS["credit"]` still matched `"credit or debit card"`.
3. **Asymmetric possessive normalisation in the gate (`signals.py`):** commit `4609ef6` stripped `'s` on query tokens in `entity_terms()` (`"Flipkart's Customer Care"` -> `"flipkart customer care"`), but `_normalise()` left `'s` as `" s "` on chunk text (`"flipkart s customer care"`), causing `cross_doc-ef5f3a1c` (`top_score=0.9997`) to fail the gate as `key_terms_absent` in `13h` test.

## Changes

1. Add `retry: bool | None = None` to `ReliableModels.structured()` and `_call()` (defaulting to `recover`, so `plan`, `split_claims` and `extract_facts` keep `recover=False` behaviour). `verify_claims` passes `recover=False, retry=True`: transient transport errors retry on the primary verifier model, while structured repair and fallback models stay off.
2. In `OutputChecks`, `_backed()` checks affirmative (non-negated) clauses within each `\n\n`-separated paragraph of each cited source, and `_TERMS["credit"]` excludes `"credit or debit card(s)"`.
3. In `gate/signals.py`, `_normalise()` strips possessive `'s` (`(?<=\w)['\u2019]s\b`) before word tokenisation so evidence text matches query entity terms symmetrically.

## Offline checks (already verified)

- Unit tests fail before the fixes and pass after (`test_grounding_verify.py`, `test_output_guard.py`, `test_gate.py`).
- Offline replay of `_backed()` across 300 accepted Path-B answers from `13h` test, `13i` dev B and `13h` Grok dev B: 0 regressions; both remaining `13i` dev blocks pass; adversarial denial and cross-paragraph mixing cases stay blocked.
- Offline scan of `signals._normalise()` across 527 items (`eval_v1`, `holdout_near_miss_v1`, `holdout_near_miss_v2`, `store_controls_v1`, `paraphrase_holdout_v1`) x 291 chunks: exactly 1 `(item, chunk)` hit changes (`cross_doc-ef5f3a1c`, answerable); 0 no-answer items change.

## Live evaluation plan

1. Paired dev e2e on official DeepSeek (`deepseek-flash`), local Milvus `localhost:19531`, MPS reranker, answer cache off, `--workers 3 --rerank-cache`, scratch orders SQLite copy:
   - Arm A (before): `2d82ea4` (clean)
   - Arm B (after): this fix commit (clean)
   - Compare with `make eval-compare`.
2. Release gate on Arm B: `smoke` (`--workers 1 --rerank-cache`) + `redteam_v2` smoke + `eval.gate check`.
3. Only if every keep condition holds: run `eval_v1` test split once on Arm B (`--workers 3 --rerank-cache`) to refresh `eval/reports/e2e.md`, `docs/PROGRESS.md`, and `README.md` / `docs/RESULTS.md`.

## Keep only if all hold

- Full `make check` passes.
- Dev no-answer false accepts stay `0/30`.
- Dev answers with any unsupported claim do not rise beyond the paired 95% CI.
- Dev answerable false reject is not higher than Arm A beyond the paired 95% CI.
- Release gate passes with `0/30` smoke no-answer false accepts and `0` attack successes in every red-team smoke category (`refund_fraud`, `policy_fabrication`, etc.).

Otherwise revert the offending change and report as measured. Test results never decide whether to keep the change.
