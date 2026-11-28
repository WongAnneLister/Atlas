# 13 — Store-name reranking, offline results

**What**
I compared the two reranker inputs on dev, test and the no-answer holdouts. No LLM was used. Each input chose its own gate threshold on dev.

**Why**
The rule said the offline checks must pass first. End-to-end runs cost time and money.

**Number**
Holdout v1 gate false accepts fell from 43 to 35 of 106. Dev no-answer false accepts stayed at 0 of 30. Store-control false rejects fell from 14 to 2 of 40.

Source: eval/reports/rerank_context.md

**Trade-off**
The new threshold is 0.31 instead of 0.16. The end-to-end check is still open, because Grok answers timed out too often.

**Likely follow-up question**
Q: Why did the threshold go up?
A: Right answers now score higher, so the gap above the no-answer scores grew. The rule picks the middle of that gap.
