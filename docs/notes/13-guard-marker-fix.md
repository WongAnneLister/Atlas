# 13 — Citation markers now cover their whole answer part

**What**
The output guard now lets a sentence use the marker that closes its answer part. I also stopped "credit card" from counting as a promise of credit. Real blocked sentences became regression tests.

**Why**
Good answers were blocked because quoted policy sentences sat before the only marker. Each block turned a correct answer into a handoff.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
A sentence now trusts a marker it does not carry. Its source must still state the promise, its terms and any amount. So a made-up promise still fails.

**Likely follow-up question**
Q: Why not put a marker after every sentence?
A: That changes every answer and its citations. Fixing the check is smaller and keeps answers the same.
