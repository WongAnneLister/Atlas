# 13 — The test run waits for model quota

**What**
I tried the one test run for store-name reranking twice. Both runs were refused by my run checks. The model provider's account had run out of quota.

**Why**
A run full of provider errors would measure the outage, not the agent. So the checks refuse it, and nothing is reported.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
The change is already the default without a test result. Dev, the holdouts and the release gate all passed first, which the rule required.

**Likely follow-up question**
Q: Why did small test calls still work?
A: The provider charges a deposit before each call. Tiny calls fit the last balance, real ones did not.
