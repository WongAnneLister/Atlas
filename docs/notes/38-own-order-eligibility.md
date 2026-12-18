# 38 — "Can I return my order?" is checked against the order

**What**
I made the bot read the order before it answers a return question about it.
A small extra model call spots policy questions about the customer's own purchase.
Those questions reuse the refund steps: find the order, read it, check the policy.
The reply gives the decision and never starts a refund.

**Why**
Before, "can I return what I bought last week?" got a general policy answer.
It said "yes, within 30 days", but nobody looked at the purchase.
A wrong yes about the customer's own order hurts trust more than a handoff.

**Number**
I first built a frozen set of 52 questions, with 12 general policy controls.
On test, replies given without reading the order fell from 3 of 20 to 0.
The right outcome rose from 11 of 20 to 19 of 20.
General controls on test kept their cited answers: 5 of 6, before and after.
Source: eval/reports/own_order.md

**Trade-off**
Mean tokens per question rose from about 3,400 to about 5,200.
Some policy questions now cost one more small model call.
A vague question waits for the customer to pick the order.
One test question still created a refund, because it was classed as a return request.

**Likely follow-up question**
Q: Why not add this flag to the intent classifier?
A: I tried that first.
On the same day, intent accuracy fell from 90.5% to 88.1%.
So I kept the classifier prompt unchanged and moved the check into its own call.
