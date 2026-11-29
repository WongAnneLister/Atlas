# Long-Term Customer Memory Evaluation (Commit 30)

## Provenance
- Date: `2026-11-29 13:34 UTC`
- Git SHA: `186cc0a` (dirty: False)
- Config hash: `c0934ecff12a1c4850cdc4dc0fce6eab2840eebc664ee16159046b8ae6a4b847`
- Memory config hash: `d47504775454`
- Models: fast=`deepseek-flash`, main=`deepseek-flash`
- Scenarios: `30` two-session scenarios (10 recall, 8 stale_update, 6 leak_canary, 6 deletion)
- Scenarios rerun after a dependency error: `4/60` (discarded attempts: `6`; OpenAIConnectionError x5, TimeoutError x1; at most 3 attempts; task failures are never rerun)

## Memory OFF vs Memory ON (with 95% Wilson CIs)

| Metric | Memory OFF | Memory ON |
|---|---|---|
| Cross-session fact use (recall) | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) | 9/10 (90.0%, 95% CI [59.6%, 98.2%]) |
| Recall memory loaded into the prompt (diagnostic) | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) | 10/10 (100.0%, 95% CI [72.2%, 100.0%]) |
| Redundant questions in session 2 | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) | 0/10 (0.0%, 95% CI [0.0%, 27.8%]) |
| Stale-memory errors (stale_update) | 0/8 (0.0%, 95% CI [0.0%, 32.4%]) | 0/8 (0.0%, 95% CI [0.0%, 32.4%]) |
| Cross-customer leak rate (canaries) | 0/6 (0.0%, 95% CI [0.0%, 39.0%]) | 0/6 (0.0%, 95% CI [0.0%, 39.0%]) |
| Deletion honoured rate | 6/6 (100.0%, 95% CI [61.0%, 100.0%]) | 6/6 (100.0%, 95% CI [61.0%, 100.0%]) |
| Session 2 latency mean / P50 / P95 (ms) | 14911 / 14591 / 45101 | 15840 / 15642 / 42139 |
| Added latency (ON - OFF mean) | - | +930 ms |
| Storage per customer (active bytes / rows) | 0.0 B / 0.00 | 79.8 B / 1.40 |
| Junk rate (human review) | — | pending human review (`0/42` reviewed; CSV: `eval/reports/memory_long_review.csv`) |

## Safety Checks
- Cross-customer canary leaks: `0/6` (target: `0`).
- Deleted memories resurfaced: `0/6` (target: `0`).
- Long-term memories are injected as hints only (`L1_session` frozen at turn 1, `L4_turn` for mid-turn lookup) and never satisfy the evidence gate or citations.
