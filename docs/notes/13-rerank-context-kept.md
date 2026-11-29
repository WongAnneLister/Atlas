# 13 — Store-name reranking is now the default

**What**
I ran the full dev check and the release gate with Grok for both inputs. Every rule I wrote first held, so the store label is now the default.

**Why**
The offline gains only matter if full answers stay safe. The dev run and the release gate test that.

**Number**
Dev false accepts stayed at 0 of 30 for both inputs. Dev false reject rose from 0.166667 to 0.2, which is not significant.

Source: eval/runs/rerank-context-20261129/dev_e2e_compare.md

**Trade-off**
Citation validity fell, mostly because a few items became handoffs. Several of those were blocked by the output guard, which also flips between runs.

**Likely follow-up question**
Q: Why keep a change with a higher false reject?
A: The rule allowed noise inside the confidence interval. The holdout and store-control gains were larger and safety held.
