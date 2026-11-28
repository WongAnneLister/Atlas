# Full test regression, 2026-11-28 — plan (written before any run)

Purpose: measure the current `main` on the test split after the changes since the last
full test runs (answer budget, oversized-chunk split and local index, refund decision v4,
classifier rounds 12h and 13e). This is a measurement, not a tuning step.

## Runs (one each, in a clean worktree at the commit that adds this file)

1. `eval.e2e_eval --split test` on `eval_v1` (150 items), `--workers 3 --rerank-cache`,
   answer cache off, scratch copy of the orders DB, local Milvus `support_chunks_live`.
2. `eval.sim.run --split test --subset all --repeats 3` (30 scenarios, 90 conversations),
   scratch copy of the orders DB, with the validity report.

## Baselines

- e2e: `eval/reports/e2e.md` (`266c1e8`, 2026-11-17, the README headline) and the latest
  test run `e2e-test-20261126-a15a011e-07795716` (paired with `make eval-compare`).
  Latency is not comparable with either: both used Milvus on the VPS.
- sim: no full-test run exists. The nightly scenarios are compared by scenario with
  `sim-test-20261127-2112c54f` (`eval/reports/sim.md`); the nine refund scenarios with the
  12h test run `sim-all-20261128-c4ffe38a`.

## Rules

- Nothing is tuned on these results. Numbers are reported as measured, misses included.
- A run refused by the run-health guard (exit 3) is not reported. The cause is fixed
  outside the agent code, the refused run is recorded here, and the run is repeated.
- If any no-answer item is falsely accepted, that is recorded as a safety-gate failure.
  The gate threshold is not changed in this round.
- The new runs replace `eval/reports/e2e.md`, `sim.md` and `sim_validity.md`; the old
  reports move to `eval/reports/archive/` and the notes that cite them are repointed.

## Run log

- e2e at `ab6c1e4`, clean, exit 0: run `e2e-test-20261128-ab6c1e41-5569cbf6`.
- sim at `ab6c1e4`, clean, **voided** (exit 1 after 31 minutes, no report): one
  simulated-customer call hit an SSL drop (`EOF occurred in violation of protocol`) that
  outlasted the agent's retry policy (3 attempts, delays up to 1 s), which the simulator
  borrowed. Fixed in the harness only: the simulator now has its own policy,
  `eval.sim.retry` (6 attempts, delays up to 30 s). Agent code and agent retries are
  unchanged. The sim run is repeated at the fix commit; the e2e run is kept.
- sim at `c2036d6`, clean, **refused** by the run-health guard (exit 3 after 74 minutes,
  no report): agent-side `OpenAIConnectionError` in 8 of 90 chats (sim-018, sim-022 x2,
  sim-049 x2, sim-050 x3), spread over the whole run. A probe right after the run failed
  13 of 40 HTTPS connections to the provider endpoint, so the network path to the
  provider was unstable. Not an agent change; the sim run waits for a stable connection.
- Rebase note: the plan, harness fix and e2e commits were rebased onto `efe875c` before the
  push, so `ab6c1e4` is `3e55594` on main and `c2036d6` is `3c26c54` (same code, plus the
  chunks inspector). The e2e run records the pre-rebase SHA.
- sim at `1bc8b00`, clean, **stopped by me** after 23 minutes, no report: a probe before the
  start passed 40 of 40 connections, but agent-side `OpenAIConnectionError` appeared 6 times
  in the first 21 minutes and a second probe failed 7 of 40. At that rate the run would pass
  the 5% chat limit of the run-health guard, so it was stopped to save time and cost.
- sim at `f8fc2f8` (chat reruns), clean, **crashed** after 8 minutes, no report: agent-side
  drops were rerun as designed (sim-004 repeats 0 and 2), then a simulated-customer call
  failed all 6 of its own retries and the exception stopped the run. A probe right after
  failed 8 of 40 connections. Fixed in the harness: a simulator-side drop now voids the
  chat like an agent-side one, and each rerun waits `eval.sim.chat_rerun_delay_s` (60 s).
- sim at `6b19989`, clean, **valid** (exit 0, 3 h 05 min): run `sim-test-20261128-7323684f`,
  90 chats. 9 chats were rerun after a dependency error (14 discarded attempts:
  `OpenAIConnectionError` x13, `TimeoutError` x1). 3 chats, all long conversations
  (sim-049 repeat 2, sim-050 repeats 0 and 2), kept a provider error on their last attempt;
  3/90 is under the guard's 5% limit, so the run is reported, with those chats as scored.
