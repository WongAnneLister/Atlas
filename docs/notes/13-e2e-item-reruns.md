# 13 — End-to-end items rerun after a network drop

**What**
An end-to-end eval item now runs again if a provider or network error hit it. It gets at most three attempts, on a fresh thread. An answer, refusal or handoff the agent chose is never rerun.

**Why**
Two dev runs were refused because connection drops hit 8 and 10 of 150 items. The agent was fine, but the network kept voiding whole runs.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
A bad network makes runs longer, and every rerun is counted in the report. If an item fails all three times, the run is still refused.

**Likely follow-up question**
Q: How do you know a rerun is not hiding a real failure?
A: Only errors from the provider or network trigger it. The agent's own choices always stay as they are.
