# 30 — Long-term memory recall fix evidence

**What**
I measured the fixed long-term memory path before and after the code change. I also ran the smoke release gate and red-team smoke checks. I updated the live report, README results table, and progress log.

**Why**
Before the code fix, unmodified code still scored zero on the fixed scenarios. Measuring before and after on the same questions proves the code change caused the gain. The release gate confirms the change adds no safety regressions.

**Number**
Cross-session fact use rose from 0/10 (0.0%) off to 9/10 (90.0%) on. Stale errors stayed 0/8, canary leaks stayed 0/6, and deletion stayed 6/6. Mean session-two latency rose by +930 ms with memory on.
Source: eval/reports/memory_long.md

**Trade-off**
Returning customers with saved memories pay about one second of extra turn-one latency. One recall case still missed because rewrite kept the wording and handed off. The feature remains off by default until product teams opt in.

**Likely follow-up question**
Q: Why did the unmodified agent still score zero after fixing the scenarios?
A: Turn one in a new session skipped query rewrite completely. Retrieval never saw the saved product model, so the evidence gate failed closed.
