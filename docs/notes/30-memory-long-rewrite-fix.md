# 30 — Rewrite turn-1 queries with session memory and pass profile to answer

**What**
I updated query rewrite to run on turn one when a customer profile is loaded. I also updated the rewrite prompt to use memory hints while preferring current messages. Finally, I forwarded the customer profile into the legacy answer prompt layout.

**Why**
Before this fix, turn one in a new session skipped query rewrite completely. Questions that omitted a past product model never reached retrieval with that model. The legacy answer layout also dropped the loaded customer profile silently.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
Running rewrite on turn one adds one fast model call for returning customers with memories. Customers without stored memories or with long-term memory off pay zero extra calls. Memory still stays hints only and never bypasses the evidence gate.

**Likely follow-up question**
Q: Could turn-one rewrite inject an old product when the customer switched models?
A: The rewrite prompt puts the current message first and forbids adding old items. The stale-update eval group tests this directly across eight product and store switches.
