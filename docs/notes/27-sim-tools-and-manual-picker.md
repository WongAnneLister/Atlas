# 27 — Trace tool-call metrics and manual order picker entry

**What**
I updated the refund order picker to accept manually entered order IDs. Each typed order ID is checked against the signed-in customer account. I also read tool calls from the graph trace inside the simulator runner. Finally, I scoped tool loop checks to one turn at a time.

**Why**
The old picker showed only five recent orders and rejected older owned orders. All order-picker simulator scenarios failed because their target orders were older. Meanwhile, template order replies hid tool calls from chat messages, causing zero scores.

**Number**
No number yet. I will measure the full test suite and release gate next.

**Trade-off**
Manual entry adds one database lookup when an order is outside the recent list. Checking ownership on that lookup keeps cross-customer isolation intact. Per-turn loop counting avoids false alarms when follow-up turns re-read the same order.

**Likely follow-up question**
Q: Could a customer type another person's order ID into the manual picker?
A: No. The refund node checks the typed ID with the customer-scoped order service. The customer ID always comes from the signed session token, never the request body. Foreign or unknown IDs still fail closed and hand off to a human.
