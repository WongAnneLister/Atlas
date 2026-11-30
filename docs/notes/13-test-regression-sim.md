# 13 — Full test regression, simulator half

**What**
I ran all 30 test chat scenarios three times each on the current code. The harness reran chats that the network broke. I compared the result with the last nightly run and the refund run.

**Why**
The end-to-end test only checks single questions. Real customers have multi-turn chats with orders and refunds. This run shows how the whole agent handles them today.

**Number**
Task success is 57.78% over 90 chats. No chat ever touched another customer's data. Nine chats were rerun after a dependency error.

Source: eval/reports/archive/sim-6b19989.md

**Trade-off**
Three long chats still hit network errors, so that category is not readable. The run took three hours because each rerun waited a minute.

**Likely follow-up question**
Q: Which chat types are weakest?
A: Long chats, order pickers and red-team chats all scored zero. Topic switches were also weak.
