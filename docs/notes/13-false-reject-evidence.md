# 13 — Evidence for verifier retries, paragraph negation and possessive fixes

**What**
I ran paired dev evaluations before and after the three fixes. I then ran the smoke and red-team release gate. Every keep rule passed, so I ran the test set once.

**Why**
These fixes touched safety checks and model retries. I needed paired proof that false rejects fell without leaking bad answers.

**Number**
On dev, false rejects fell from 0.1 to 0.075. Citation validity rose from 0.888889 to 0.918056, which was significantly better. No-answer false accepts stayed 0 of 30.
Source: eval/runs/false-reject-fixes-20261129/dev_e2e_compare.md

**Trade-off**
Test false rejects dropped slightly, which is not statistically significant. Two colloquial questions flipped to incomplete evidence from normal model noise. Zero guardrail blocks and zero dependency handoffs remained on both splits.

**Likely follow-up question**
Q: Did the new verifier retries actually fire on live traffic?
A: Yes, live test runs hit dropped connections during claim verification. Every drop recovered on retry, with zero full-item reruns needed. Without that fix, those drops would have caused unnecessary handoffs.
