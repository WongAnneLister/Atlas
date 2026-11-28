# 13 — Rerun a simulated chat when the network voids it

**What**
A simulated chat now starts again if a provider or network error hit any turn. It gets at most three attempts. A chat where the agent simply failed the task is never rerun.

**Why**
The network to the model provider kept dropping during long runs. Each drop voided a whole 90-chat run, and the run checks refused it. Rerunning only the broken chats keeps the run usable.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
A bad network makes runs take longer. The report counts every rerun, so a reader can see how often it happened. If a chat fails all three times, the run is still refused.

**Likely follow-up question**
Q: Is this not just retrying until you get a good score?
A: No. Only dependency errors trigger a rerun. A wrong answer or a failed task always stays.
