# 30 — Ground long-term memory eval scenarios in real KB models

**What**
I updated the long-term memory eval scenarios to use real product models from our catalog. Each recall prompt now omits the model and asks a question shared by multiple products. I also added unit tests and saved the rewritten query for debugging.

**Why**
Five hair dryer models in the old eval did not exist in the knowledge base. Because those models had zero documents, the evidence gate handed off even with memory on. One generic refund token also gave memory off a false pass.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
Changing the scenarios resets direct comparison against the old broken eval numbers. To stay honest, I will measure the unmodified agent on the new scenarios first. That adds one extra live eval run before any code fix.

**Likely follow-up question**
Q: Why not keep the old questions and add fake documents for those models?
A: Adding fake documents would distort the real product catalog and retrieval benchmarks. Fixing the eval to match the real catalog tests true cross-session recall honestly.
