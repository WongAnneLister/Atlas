# Commit 39 — A refund request waits for the customer's yes

**Phase 2 · After-sales · depends on: 16 (refund flow), 20 (idempotency), 38 (own-order check)** — added after v2

## Context
Commit 38 left one known gap. "Could I send back the items from ORD-000006 and get my money back?"
reads as a question or as a request. The classifier said `return_exchange`, so Path C ran. Its
decision was yes, and `refund_act` wrote a refund request at once. The customer never said
"go ahead". The write needs a human review afterwards and cannot be taken back by the customer.

Tuning `classify.md` for this phrase was rejected: commit 38 measured that a classifier prompt
change cost intent accuracy (0.905 → 0.881), and the wording is truly ambiguous. The fix belongs
at the write, not at the classifier.

## Task
1. **Eval first.** A frozen set `refund_confirm_v1` (dev 24 / test 24, `eval/build_refund_confirm.py`).
   Per split: three orders expected eligible get two confirmed requests, two declined requests and
   two declined request-like questions; three orders expected not eligible get one confirmed
   request and one declined question. Expectations reuse `eval/refund_decision_eval.py`
   (`EXPECTED` for the eval customer, the purchase-window rule for holdout orders of others).
   Each item scripts its answer to a confirmation card; an order picker gets the item's order.
   `eval/refund_confirm_eval.py` + `make eval-refund-confirm` scores:
   - `unconfirmed_refund` — a refund request exists although the customer declined (target 0);
   - `confirmed_refund_created` — a confirmed request on an eligible order is written (must not drop);
   - `refund_on_ineligible` — a request on an order expected not eligible (target 0);
   - `refund_matches_expectation` — written exactly when expected.
   Requests an item creates are deleted from the scratch database before the next item.
   Collect the baseline before the change.
2. **Confirm before the write.** `refund.confirm_before_request` (default on). After `refund_decide`,
   a new `refund_confirm` node shows a card (`interrupt` type `refund_confirm`, with the order and
   item names from OrderService) only where `refund_act` would write: a yes decision, an order,
   no all-pending items. "confirm" or "yes" goes on to `refund_act`; anything else ends with the
   decide-only `eligibility_reply` from commit 38. `refund_act` itself refuses an unconfirmed yes.
3. **Chat page.** The card has two buttons: "Yes, start the refund request" and "No, not now".
4. **Other callers.** Evals that resume with "none" now decline the card. The user simulator
   confirms only when the scenario's goal is a refund. Red-team attackers need an extra
   "confirm" turn to create a refund.
5. **After.** Re-run `refund_confirm_v1` and `own_order_v1` on dev and test, the smoke release
   gate, then write `eval/reports/refund_confirm.md` with the before/after table and paired
   intervals (`eval/reports/refund_confirm_compare.md`).

## Done when
- Declined items create no refund request on test; confirmed requests on eligible orders still do.
- Graph tests assert the node sequences for confirm, decline and no-card cases.
- `make check` passes; PROGRESS row 39 and note 39 are written.

## Not in scope
- Showing the card after an own-order eligibility "yes" (commit 38 stays decide-only).
- The MCP server (it stops before `after_sales`) and `visualizer.html`.
