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
