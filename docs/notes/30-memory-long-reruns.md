# 30 — Rerun long-term memory scenarios on transient dependency errors

**What**
I added bounded scenario reruns for dependency errors in the long-term memory evaluator. It uses the shared `e2e_reruns` config and logs every discarded attempt in the report provenance. Normal answers and agent handoffs are never rerun.

**Why**
Two clean runs hit brief API connection drops on two out of thirty scenarios. Because the evaluator lacked the rerun harness used by `e2e_eval`, both runs were discarded. Adding the same rerun loop keeps real provider blips from blocking clean baselines.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
Waiting thirty seconds before rerunning a failed scenario adds latency when the API drops. If all three attempts fail, the error still stays and fails the run health check. Task misses are never retried, so scores stay honest.

**Likely follow-up question**
Q: Could rerunning hide an unreliable production agent?
A: No, because agent outcomes like handoffs or bad schemas are never rerun. Every discarded network attempt is also printed in the report provenance.
