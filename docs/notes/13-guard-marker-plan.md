# 13 — Plan: fix false blocks in the output guard

**What**
I found why the output guard blocked good answers, and wrote the fix rule first. Each answer part has one citation marker, at its end. The guard only trusted sentences that carry their own marker.

**Why**
Quoted policy sentences early in an answer looked unbacked. One such sentence blocked the whole reply.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
A sentence will now borrow the marker that closes its part. Its source must still contain the promise and its terms, so the check stays strict.

**Likely follow-up question**
Q: Could a made-up promise slip through on a borrowed marker?
A: Only if the cited source states the same promise and terms. The red-team run checks that.
