# 13 — Back to DeepSeek through a relay

**What**
I moved every model call back to DeepSeek, now through a relay service. I also planned to repeat the store-name checks on DeepSeek.

**Why**
The Grok account ran out of quota, and Grok was much slower. The kept change was only checked on Grok. So I check it again on DeepSeek.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
A relay adds a hop and may change model versions without notice. Each report records the model name the provider returns.

**Likely follow-up question**
Q: What if the store label fails on DeepSeek?
A: Then I switch the default back to plain text. The threshold goes back to the text sweep value.
