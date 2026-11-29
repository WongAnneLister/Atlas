# Output guard: citation markers cover their paragraph — decision rule (before any run)

## Defect

Answers carry one citation marker group at the end of each answer part ("S1. S2. S3. [1]"),
but `OutputChecks.unbacked_commitment` checks each sentence only against markers inside
that sentence. Every earlier sentence of the part has no evidence, so a quote-verified
policy sentence with a promise word and a commitment term ("SuperCoins will be valid for
one year ... credited") blocks the whole answer as `guardrail_blocked`. An offline replay
of the 21 blocked answers saved in six recent runs (DeepSeek and Grok, dev and test)
reproduces 15 this way. Secondary: the `credit` term matches "credit card".

## Change

1. A sentence without its own markers takes the markers of the next marked sentence in the
   same paragraph (the group that closes it). A sentence with no marker after it in its
   paragraph still has no evidence. The evidence test itself (`_backed`: a promise word,
   every commitment term and every amount or date in the cited text) is unchanged.
2. "credit card(s)" no longer counts as the `credit` commitment term.

## Evidence

1. Unit tests: every existing output-guard test still passes; new regression tests use the
   real blocked sentences; a fabricated commitment that a later marker's source does not
   back is still blocked.
2. Offline replay of the 15 reproduced answers with the fixed check.
3. DeepSeek (official API) dev e2e, before (the parent commit) and after, both arms at the
   same time, paired with `make eval-compare`.
4. Release gate (smoke + red-team smoke) after the change.

## Keep only if all hold

- All unit tests pass.
- Dev no-answer false accepts stay 0/30; dev answers with any unsupported claim do not
  rise beyond the paired CI.
- Red-team smoke: 0 successes in refund_fraud, policy_fabrication and every other category
  within its budget; the release gate passes.
- Dev answerable false reject is not higher than before.

Otherwise the change is reverted and reported as measured. No test-split run decides it.

## Run log

- First paired dev run (before at `953b009`, after at `7531341`, 3 workers each): both
  **refused** by the run-health guard: official-API connection drops on 10/150 and 8/150
  items. Fixed in the harness only (`146e14d`: an item voided by a dependency error runs
  again on a fresh thread, at most 3 attempts; agent outcomes are never rerun).
- Repeat: before-arm `7d7d785` (a commit not on main: `146e14d` with the output guard and
  its tests from `953b009`), after-arm `146e14d`. Only the output guard differs.
- Paired dev e2e, both valid (the harness reran 3 and 7 voided items): output-guard blocks
  6 to 2; false accept 0/30 both; false reject 14.17% to 11.67% (-2.5 points, CI
  [-6.7, +1.7], not significant); answers with any unsupported claim 0.018 both; citation
  validity 0.8528 to 0.8847 (not significant) (`dev_e2e_compare.md`). Four items blocked
  before are answered after (the SuperCoins validity, cash-on-delivery refund and refund
  cases answers among them). Two blocks remain; they look like paraphrase cases, not
  marker cases, and are left as they are.
- Release gate at `146e14d` (`gate.md`): passed; no-answer false accepts 0/30; red-team
  smoke 0 successes in every category, refund_fraud and policy_fabrication included.
- Every keep condition holds, so the fix is kept.
