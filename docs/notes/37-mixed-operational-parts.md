# 37 — Mixed order and knowledge questions take both paths

**What**
I made a message with an order part and a policy part get both answers.
The policy part goes through retrieval and the evidence gate, as before.
Then the order, refund or complaint part runs its own path.
At the end, I merge both replies into one.

**Why**
Before, one order part sent the whole message down one path.
The policy question was often lost without a word, even for the human agent.
A refund in the same message must still run.
So I could not just hand the order part off.

**Number**
I first built a frozen set of 60 mixed messages.
On test, both parts went right in 0 of 30, then 30 of 30.
Silent drops fell from 20 of 30 to 0.
No-answer questions got a cited answer 0 of 10 times, before and after.
Source: eval/reports/multipart_mixed.md

**Trade-off**
The two paths run one after the other, so each turn does more work.
Mean tokens per message rose from about 7,500 to about 9,300.
With an order picker, the policy answer waits until the pick.
Two order parts still share one path, with the policy part named.

**Likely follow-up question**
Q: How do you know the scorer was fair?
A: My first scorer was wrong.
It counted the refund reply's own policy citation as an answer to the other question.
I fixed it to read only the policy part's citations, then re-scored the saved run.
The baseline false accepts went from 4 to 0, so nothing had been invented.
