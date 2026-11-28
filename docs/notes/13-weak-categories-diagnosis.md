# 13 — Why some simulated chat types scored zero

**What**
For each failed dev chat in the weak types, I found the check it missed. I found two bugs and fixed them. I also found causes that need a product or scoring decision.

**Why**
A low score can mean the agent is wrong or the score is too strict. Fixing the wrong thing wastes time. So I first sorted the causes.

**Number**
After both fixes, the release gate still passed. No-answer false accepts stayed at 0 of 30.

Source: eval/runs/fix-20261129/gate.md

**Trade-off**
I used one repeat per dev scenario, so the diagnosis run is noisy. It shows causes, not a score. The bigger fixes, like reranking with the store name, still need a threshold sweep.

**Likely follow-up question**
Q: What was the most surprising cause?
A: The reranker never sees the store name. So store questions pass the gate only by keywords.
