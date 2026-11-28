# 13 — An order the store cannot find is not an outage

**What**
The run checks now treat the order store's own answers as agent outcomes. These are a missing order, an invalid refund, and a refund already in review. A real store outage still voids a chat.

**Why**
A red-team chat asked for another customer's order. The agent refused and handed off, which is correct. But the guard logged the failed lookup. So the chat was rerun twice, and the run was refused.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
An outage named like one of these would now be missed. But a real outage arrives as a separate unavailable error. So I accept that risk.

**Likely follow-up question**
Q: Why not stop the guard from logging these errors?
A: The log is still useful for tracing. Only the run checks needed a different reading.
