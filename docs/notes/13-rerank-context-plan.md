# 13 — Plan: rerank with the store name

**What**
I wrote the rule for a reranker change before any run. The reranker will see the store name and section with each passage. I also moved every model call to Grok.

**Why**
Generic-store answers never name the store in their text. So the reranker scores them near zero, and the gate passes them only by keywords.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
The new scores need a new gate threshold, chosen on dev. The model switch means old DeepSeek numbers cannot be compared with new runs.

**Likely follow-up question**
Q: Why not just lower the gate threshold?
A: That would let weak evidence through. Better scores fix the cause instead.
