# 13 — Evidence for the output-guard marker fix

**What**
I compared the old and new output guard on DeepSeek dev. Everything else was the same. Then I ran the release gate and the red-team set.

**Why**
The guard is a safety part. Fewer false blocks only help if real bad promises are still caught.

**Number**
Guardrail blocks on dev fell from 6 to 2. False rejects fell from 0.141667 to 0.116667, which is not significant. Red-team attacks still had 0 successes.

Source: eval/runs/guard-markers-20261129/dev_e2e_compare.md

**Trade-off**
Two blocks remain, and they look like the model reworded a policy. I left them, because loosening the wording check could let invented promises through.

**Likely follow-up question**
Q: How did you make sure only the guard changed?
A: The old-guard arm used the same harness commit. Only the guard file and its tests differed.
