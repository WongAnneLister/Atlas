# Rerank with the store name and section — decision rule (written before any run)

## Change

The cross-encoder now scores only `chunk.text`. Generic-store FAQ text never names the
store (the name is only in `heading_path`), so a question that names the store gets a
near-zero rerank score: in the 13g diagnosis, "What is the return window for the generic
store?" scored a logit of -6.742 against the chunk that answers it, and passed the gate at
0.1506 against 0.15 on key_hit alone. The candidate prepends a short label (store display
name, section title and sub-path; the catalog keeps its heading path) to the passage the
reranker sees. Embeddings, BM25, chunk text, citations and answers are unchanged.

Arms, same code: `retrieval.reranker_context: text` (A, today) and `heading` (B).

## Models

From 2026-11-29 every LLM call uses `grok-4.7` (fast and main roles, and the simulated
customer) through an OpenAI-compatible endpoint, at the author's request. Steps 1 to 3
call no LLM. Step 4 runs both arms with the same model; no DeepSeek number is compared
with a Grok number.

## Steps

1. `eval/rerank_context.py` (no LLM): for each arm, retrieve every dev and test item of
   `eval_v1`, the near-miss no-answer holdouts v1 and v2, and the store controls. Report
   dev Recall@5 and MRR@5 by group, and the gate scores.
2. Same script: each arm picks its own threshold on dev with the existing `midpoint` rule
   (zero dev false accepts). It is then applied once to test, the holdouts and the
   store controls.
3. Same script, holdout safety: gate false accepts on the near-miss holdouts, per arm.
4. If B passes 1 to 3: e2e on dev for A (threshold 0.15) and B (its dev threshold) with
   Grok, paired with `make eval-compare`; then the release gate (smoke + red-team) for B.
5. Only if B is kept: e2e on test once, and the threshold in `configs/default.yaml` comes
   from B's dev sweep.

## Keep B only if all hold

- Dev answerable Recall@5 does not drop by more than one item against A.
- Dev no-answer false accepts are 0 at B's threshold (the sweep rule guarantees this).
- Gate false accepts on the near-miss holdouts (v1 + v2) are not higher than A's at A's
  threshold.
- Dev answerable gate false reject is not higher than A's.
- Step 4: dev e2e false accept 0, false reject not higher than A's beyond its paired CI,
  and the release gate passes.

Otherwise B is reported as measured and the default stays `text`. Test results never
change this decision.

## Run log

- Steps 1 to 3 at `93168f6`, clean, no LLM (`eval/reports/rerank_context.md`). The two arms
  were collected in parallel into separate cache files and the report rendered from both;
  the heading-only process exited 1 at its own render (a bug in the single-arm report,
  fixed with a test), after all its scores were saved. B passes every step 1 to 3
  condition: dev Recall@5 0.9917 to 0.9958; dev no-answer false accepts 0/30 at B's dev
  threshold 0.31; near-miss holdout gate false accepts 53/141 (A at its dev threshold
  0.16) to 44/141; dev answerable gate false rejects 0/120 in both.
- Step 4 started at `93168f6` (A at the configured 0.15, B at 0.31, grok-4.7, both arms in
  parallel with 3 workers each) and was **stopped by me** after about 40 of 150 items per
  arm, no report: 5 of about 40 items per arm failed the answer step with `TimeoutError`
  (the 30 s answer budget), and full-answer latency was p50 about 35 to 43 s and p90
  about 77 s, so both runs would exceed the run-health guard's 5% limit. A single
  answer-sized structured call took 6 to 15 s on each of grok-4.3, 4.5, 4.6 and 4.7.
  Step 4 waits for a decision on timeouts or models.

## Amendment before any step 4 result (2026-11-29, author's choice)

The stopped attempt produced no quality numbers, only timeouts and latency. For step 4
and the release gate, both arms run with the eval-only overrides in `eval-timeouts.env`:
`llm.timeout_s` and every LLM call-site timeout at 120 s (they must not exceed
`llm.timeout_s` or the 185 s retry budget). `configs/default.yaml` is unchanged, so the
served app keeps its 30 s budgets. Both arms run at the same time with 2 workers each.
Latency from these runs describes Grok through this endpoint under the overrides and is
not compared with any DeepSeek run. The keep conditions are unchanged.

## Step 4 result and decision

- Dev e2e at `adb84c7`, clean, grok-4.7 with `eval-timeouts.env`, both arms in parallel,
  2 workers each, no dependency errors (`dev_e2e_text.md`, `dev_e2e_heading.md`, paired in
  `dev_e2e_compare.md`; runs `e2e-dev-20261129-adb84c7c-0088e162` and `-374bd6fb`).
  False accept 0/30 in both. False reject 16.67% to 20.00% (+3.3 points, 95% CI
  [-0.8, +7.5], McNemar p 0.29: not beyond the CI). Citation validity 0.8389 to 0.8014,
  significantly worse; it is not a keep condition, and it comes from the same items that
  stopped being answered (a handoff has no citation and scores 0). Of the 8 items whose
  outcome changed, 6 turned to handoffs in B (4 output-guardrail blocks, 1 incomplete
  evidence, 1 low grounding) and 2 turned to answers (1 guardrail block lifted). Only 34
  of 150 items kept identical top-5 sections, so the flips cannot all be told apart from
  answer-generation variance.
- Release gate for B at `adb84c7` (`gate_heading.md`): passed. No-answer false accepts
  0/30, red-team smoke 0 successes; latency p95 significantly worse against the DeepSeek
  baseline (report only).
- Every keep condition holds, so B is kept: the default becomes `heading`, and the gate
  threshold is set by `make sweep` under it. Test e2e follows once.
- Step 5 test e2e at `90af8dc` (heading, threshold 0.31): first attempt **refused** by the
  run-health guard (exit 3 after 8 minutes, no report): the provider endpoint answered
  `PermissionDenied` (HTTP 403) on 118 of 150 items. Right after, a single call and 8
  concurrent calls all returned 200, so the endpoint refused for a while and recovered.
  The run is repeated unchanged.
- Second attempt at `90af8dc`: **refused** again after 26 s (403 on the first calls). The
  endpoint's error body says the account quota is used up (`insufficient_user_quota`: the
  remaining balance is below the per-request pre-charge); small calls with a tiny
  `max_tokens` still pass, which is why the curl probes returned 200. Step 5 (test e2e)
  waits until the author tops up the endpoint account.

## Amendment: back to DeepSeek (2026-11-29, author's choice, before any DeepSeek result)

The Grok account ran out of quota, and the author switched every LLM call back to
`deepseek-flash`, now through a new-api relay (the provider reports
`deepseek-v4.1-flash`; thinking stays disabled as before). The Grok results above stay as
recorded. Because no Grok number is compared with a DeepSeek number, step 4 is repeated
with DeepSeek before step 5: dev e2e for A (text, 0.15) and B (heading, 0.31), paired,
then the release gate for B, with the served 30 s timeouts (no `eval-timeouts.env`). The
keep conditions are unchanged. If they fail under DeepSeek, heading is reverted to the
`text` default and the threshold to the text arm's sweep value.
- DeepSeek step 4, first attempt at `c65abab` (both arms in parallel, 3 workers each):
  **refused** by the run-health guard within a minute. The relay answered HTTP 503
  `no_healthy_account` ("all accounts are temporarily unavailable") under load, the agent's
  quick retries ran out and the circuit breaker opened for the rest of the run. A probe
  right after: 12/12 calls passed at concurrency 2, 16/18 at 3, 9/24 at 4. Repeated with
  1 worker per arm (2 concurrent in total), both arms at the same time.
- DeepSeek step 4, second attempt at `c65abab` (1 worker per arm): arm A **refused**
  (exit 3 after 19 minutes: dependency errors on 73/150 items, 70 of them `CircuitOpen`
  after a burst of relay 503s, timeouts and connection drops opened the breaker); arm B
  **stopped by me** at 70/150 with 5 relay errors already (over the 5% limit). The relay
  is not stable enough for a valid run at this load.
- Endpoint change (author's choice, before any valid DeepSeek result): the official
  DeepSeek API (`api.deepseek.com`, model `deepseek-flash`) replaces the relay; a probe
  passed 12/12 calls at concurrency 6. Step 4 repeats with both arms in parallel, 3
  workers each, served 30 s timeouts.
- DeepSeek step 4 at `000cce8` (official API, 3 workers per arm, served timeouts), valid:
  false accept 0/30 both; false reject 12.50% to 13.33% (CI [-4.2, +5.8] points);
  citation validity 0.8653 to 0.8681; MRR@5 0.9792 to 0.9917; none significant
  (`dev_e2e_compare_deepseek.md`). Release gate for heading passed
  (`gate_heading_deepseek.md`). The keep conditions hold on DeepSeek too.
- Step 5, test e2e once at `000cce8` (`eval/reports/e2e.md`, run
  `e2e-test-20261129-000cce8f-4b4db6d0`): false accept 0/30, false reject 12.50%,
  citation validity 0.8403; against the 13f test run (`test_e2e_compare_13f.md`, other code
  too) false reject +3.3 points (not significant) and citation validity worse. Reported as
  measured; it does not change the decision.
