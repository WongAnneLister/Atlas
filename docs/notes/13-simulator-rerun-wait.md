# 13 — Simulator outages also void the chat, and reruns wait

**What**
A dropped connection on the simulated customer's side now voids the chat too. Before a rerun, the harness waits one minute. A real bug still stops the run at once.

**Why**
The first rerun run crashed after eight minutes. The simulated customer ran out of retries during a long outage. An instant rerun would likely hit the same outage.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
Each rerun adds a minute, so a bad network can make the run much longer. The cap of three attempts still holds, and every rerun is counted in the report.

**Likely follow-up question**
Q: How do you tell an outage from a bug?
A: I only rerun errors the retry code calls transient, like connection drops and timeouts. Anything else is raised.
