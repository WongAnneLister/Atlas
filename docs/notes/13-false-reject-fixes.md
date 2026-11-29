# 13 — Verifier retries, paragraph negation and possessive evidence

**What**
I fixed three false-reject bugs across verification, output checks and the evidence gate. The verifier now retries dropped connections without using repair or fallback models. Output checks ignore unrelated negations in other paragraphs, and gate text strips possessives.

**Why**
Dropped connections on the verifier caused handoffs on the first try. Unrelated negations in the same chunk blocked quoted refund policies. Possessive store names also failed to match chunk text.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
Retrying dropped verifier calls adds a short wait on flaky links. Scoping negation per paragraph keeps denial checks strict while freeing valid quotes. Both choices keep fail-closed safety intact.

**Likely follow-up question**
Q: Why not turn full recovery on for the verifier?
A: Full recovery adds repair prompts and fallback models. A bad verifier schema should still fail closed right away. Only transient network errors should retry on the same model.
