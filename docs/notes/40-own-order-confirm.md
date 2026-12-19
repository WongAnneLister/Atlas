# 40 — An own-order "yes" offers the refund card

**What**
A customer can ask if their own order can still be returned.
The bot checks the real order against the policy.
Now a "yes" also shows the confirmation card from the last commit.
One click starts the refund request in the same turn.

**Why**
Before, the bot only said that the order could be returned.
The customer then had to ask again in a new message.
That new message goes through the classifier again and can go wrong.
The card keeps the checked decision and the write in one flow.

**Number**
I first added confirmed questions on eligible orders to my eval set.
On test, 0 of 6 wrote a refund request before.
After the change, 6 of 6 did.
Declines and ineligible orders still wrote nothing.
Source: eval/reports/refund_confirm_v2.md

**Trade-off**
The answer to a plain question now waits for a click.
A customer who only wanted to know must press "No, not now".
I kept this because the card text already says the order can be returned.
The card needs no model call, so tokens stayed the same.

**Likely follow-up question**
Q: Why not answer first and show the card after the answer?
A: The card is a graph pause, so it must come before the final reply.
Answering first would need a second pause after the reply step.
I chose one card for both paths, so the logic stays in one place.
