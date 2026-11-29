# 13 — Store-name reranking checked again on DeepSeek

**What**
I repeated the dev comparison and the release gate on DeepSeek. Then I ran the test set once.

**Why**
The change was kept on Grok, but the agent now runs on DeepSeek. A result on one model does not prove it holds on another.

**Number**
On dev, false reject went from 0.125 to 0.133333, which is not significant. False accepts stayed at 0 for both inputs.

Source: eval/runs/rerank-context-20261129/dev_e2e_compare_deepseek.md

**Trade-off**
The test false reject is higher than in the last full test run. That run used older code, so the cause is mixed. One new handoff came from the refund-status classifier rule.

**Likely follow-up question**
Q: Did the Grok drop in citation quality come back?
A: No. On DeepSeek, citation validity stayed the same for both inputs.
