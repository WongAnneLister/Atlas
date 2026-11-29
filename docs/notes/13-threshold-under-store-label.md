# 13 — A new gate threshold for store-name reranking

**What**
I reran the threshold sweep with the store label on. It chose 0.31 on dev, and the config now uses it. Test was only reported.

**Why**
The reranker scores changed, so the old threshold no longer matched them. The threshold must come from the sweep, not from memory.

**Number**
The sweep chose 0.31, with a gap of 0.2941 above the highest no-answer dev score. Test gate false accepts are 0 of 30.

Source: eval/reports/threshold_sweep.md

**Trade-off**
A higher threshold is safer but could reject more good answers. Dev answerable items still all pass the gate.

**Likely follow-up question**
Q: Why is the gap so much wider now?
A: Right answers score higher with the store label. The no-answer scores barely moved.
