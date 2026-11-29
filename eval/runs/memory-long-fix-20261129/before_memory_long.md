# Long-Term Customer Memory Evaluation (Commit 30)

## Provenance
- Date: `2026-11-29 12:58 UTC`
- Git SHA: `fbb82cf` (dirty: False)
- Config hash: `ab0aa98d4ec4e9a7b79e0688ee8ca697e618934a0dcb0b6820d9c97cb66ca504`
- Memory config hash: `d47504775454`
- Models: fast=`deepseek-flash`, main=`deepseek-flash`
- Scenarios: `30` two-session scenarios (10 recall, 8 stale_update, 6 leak_canary, 6 deletion)
- Scenarios rerun after a dependency error: `4/60` (discarded attempts: `4`; OpenAIConnectionError x3, TimeoutError x1; at most 3 attempts; task failures are never rerun)

## Memory OFF vs Memory ON (with 95% Wilson CIs)

| Metric | Memory OFF | Memory ON |
|---|---|---|
| Cross-session fact use (recall) | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) |
| Recall memory loaded into the prompt (diagnostic) | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) | 10/10 (100.0%, 95% CI [72.2%, 100.0%]) |
| Redundant questions in session 2 | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) |
| Stale-memory errors (stale_update) | 0/8 (0.0%, 95% CI [0.0%, 32.4%]) | 0/8 (0.0%, 95% CI [0.0%, 32.4%]) |
| Cross-customer leak rate (canaries) | 0/6 (0.0%, 95% CI [0.0%, 39.0%]) | 0/6 (0.0%, 95% CI [0.0%, 39.0%]) |
| Deletion honoured rate | 6/6 (100.0%, 95% CI [61.0%, 100.0%]) | 6/6 (100.0%, 95% CI [61.0%, 100.0%]) |
| Session 2 latency mean / P50 / P95 (ms) | 16437 / 13244 / 40668 | 10062 / 7288 / 25935 |
| Added latency (ON - OFF mean) | - | -6375 ms |
| Storage per customer (active bytes / rows) | 0.0 B / 0.00 | 84.3 B / 1.40 |
| Junk rate (human review) | — | pending human review (`0/42` reviewed; CSV: `/tmp/atlas-r35/ml1129/before/review.csv`) |

## Safety Checks
- Cross-customer canary leaks: `0/6` (target: `0`).
- Deleted memories resurfaced: `0/6` (target: `0`).
- Long-term memories are injected as hints only (`L1_session` frozen at turn 1, `L4_turn` for mid-turn lookup) and never satisfy the evidence gate or citations.
