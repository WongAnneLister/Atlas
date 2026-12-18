# 39 — A refund request waits for the customer's yes

**What**
I added a confirmation card before the bot writes a refund request.
When the policy check says yes, the bot shows the order and two buttons.
Only "yes, start it" writes the request.
"No" ends with the checked answer and writes nothing.

**Why**
Some refund messages read as a question or as a request.
The classifier sometimes read it as a request.
Then the bot created a refund request that the customer never asked for.
I fixed the write step, not the classifier, because the wording is truly unclear.

**Number**
I first built a frozen set of 48 refund messages with scripted answers.
On test, refunds written after a "no" fell from 10 of 15 to 0.
Confirmed requests on eligible orders were still written: 6 of 6, before and after.
The smoke release gate passed.
Source: eval/reports/refund_confirm.md

**Trade-off**
A customer who clearly asked for a refund now needs one more click.
Every eval and the user simulator had to learn to answer the new card.
Token use did not change, because the card needs no model call.
Latency in my after-run was higher, but even items without a card slowed down.

**Likely follow-up question**
Q: Why not just make the classifier better at this wording?
A: In the last commit, a classifier prompt change cost me intent accuracy.
And some messages really mean both things.
A confirmation before any write is safe whatever the classifier says.
