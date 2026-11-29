# 27 — Per-role LLM endpoints and scripted simulator early-done guard

**What**
I added optional per-role provider and endpoint overrides in the model factory. The user simulator can now point to a local OpenAI-compatible server. I also blocked early stop tags on multi-turn scripted chats without checkpoints.

**Why**
Running multi-turn evaluations with cloud models costs a lot of money. Previously, every model role shared one provider and one base URL. Local models also sent the done tag on turn one and skipped scripted follow-ups.

**Number**
No number yet. I will measure full simulator runs in a later commit.

**Trade-off**
Per-role environment variables add a few more settings to configure. Switching providers clears global extra options so vendor flags do not leak. This small setup cost saves cloud spend during multi-turn testing.

**Likely follow-up question**
Q: Does moving the user simulator locally change agent benchmark scores?
A: Agent calls still run on the configured cloud provider and model. However, a different simulator writes different prompts, so paired runs must match. I still inspect transcripts with the validity table before trusting a new simulator.
