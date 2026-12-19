# 41 — The bot asks back when the product or order looks wrong

**What**
I made the refund flow ask the customer back before it guesses.
A product in none of their orders gets a question, not a guess.
The order list now shows only orders that hold that product.
If the picked order was cancelled or not delivered, a card asks about it first.

**Why**
A customer asked about a desk, but the store sells no desks.
The bot still showed every order and judged whatever they picked.
A cancelled pick went straight to a human, which felt strange.
Another pick offered a refund on products they never mentioned.

**Number**
On test, I counted decisions on an order without the named product.
They fell from 7 of 10 to 0.
Correct outcomes rose from 5 of 16 to 14 of 16.
Controls got no extra questions, and no refund was written.
Source: eval/reports/order_clarify.md

**Trade-off**
Each after-sales turn now has one more small model call.
That added about five hundred tokens per item at the median.
Three misses never reached this flow, because the classifier sent them elsewhere.
When the customer keeps an undelivered order, it still goes to a human.

**Likely follow-up question**
Q: Why not let the model judge the status instead of handing off?
A: No policy text I retrieve covers cancelled or in-transit orders.
So the safety rule stays, and a human decides those.
The new card only checks that the customer picked the order they meant.
