# 35 — Async between-turn compaction with optimistic CAS commit

**What**
I built an opt-in background compactor that runs between user turns.
It calls the summary model without holding the conversation lock.
Then it takes a short lock and checks state with CAS before saving.
CAS means compare-and-swap, which confirms no other write changed the history first.

**Why**
Inline compaction runs the summary model while the customer waits for a reply.
That adds a pause on every compaction turn.
Running compaction between turns moves that model call off the user path.
Lock-free execution also stops fast follow-up messages from hitting HTTP 409 conflicts.

**Number**
No number yet. I will measure compaction-turn latency in a follow-up GPU run.
Offline concurrency and race-condition tests pass alongside the full test suite.
Source: none

**Trade-off**
Background commits can abort when a user turn or inline fallback wins first.
When that happens, the background summary call is wasted and retried next turn.
I kept the flag off by default so offline evals stay fully deterministic.
I also kept a 1.5x hard ceiling inline fallback so history never overflows.

**Likely follow-up question**
Q: What happens if a user sends a new turn while compaction runs?
A: The live turn never blocks because the summary call holds no lock.
If the new turn finishes first, it only appends messages at the end.
Our CAS check sees the older compacted slice is unchanged and commits safely.
If an inline fallback already compacted first, CAS detects it and aborts cleanly.
