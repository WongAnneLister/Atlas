# Commit 41 — Ask back when the product or the order looks wrong

**Phase 2 · After-sales · depends on: 38 (own-order check), 39 (confirmation card), 40** — added after v2

## Context
"I bought a desk last week, can I return it?" reached the order picker. The store sells hair
dryers, headphones, monitors and air fryers, so no order held a desk. Whatever order the customer
picked was then judged instead. A cancelled, shipped or in-transit pick was handed off
(`policy_requires_human`): `check_decision` will not judge a status that no cited source names.
A partially refunded pick got a refund card for products the customer never asked about.
A person would ask back first: "I can't find a desk in your orders" or "that order was
cancelled — did you mean another one?"

## Task
1. **Eval first.** Frozen `order_clarify_v1` (dev 16 / test 16, CUST-0001, agent-authored;
   `eval/build_order_clarify.py` checks every order fact against the seeded orders database).
   Per split: 4 `product_absent` (a product the store does not sell), 3 `product_vague` (a sold
   product, no order id), 3 `product_wrong_order` (a product and an order that lacks it),
   2 `status_switch` (pick an undelivered order, then another), 1 `status_keep`, 3 controls.
   Scripted answers to every card; refund cards are always declined. Metrics: `outcome_ok`,
   `handoff`, `wrong_product_order` (an order without the named product was read),
   `extra_question` (a control was asked back), `refund_created`. Baseline on the current code.
2. **Product check.** `after_sales` becomes an entry node (`ProductCheck`): one fast call
   (`product_mention`, prompt `product_mention.md`) names the product and maps it to a store
   category (`OrderService.product_categories()`). No order of the customer's newest
   `refund.product_scan_limit` holds it → a clarifying reply from
   `order_clarify_replies.yaml`, no picker, no handoff. Otherwise the picker lists only orders
   that hold it ("Which order has the …?"), and a named order without it gets the picker with
   "Order X doesn't include any …". No product, or any failure → the turn is unchanged.
3. **Status card.** New node `refund_status_check` after `refund_load`: an order that came from
   the picker with a status in `refund.status_check_statuses` gets a card ("Order X was
   cancelled. Did you mean a different order?") with "Choose another order" (a second picker,
   then that order is loaded) and "Yes, this order" (the policy check goes on and still hands
   off when no source covers the status). Orders named by id get no card.
4. **Other callers.** Chat page: picker prompt and the status card. User simulator answers the
   status card (`status_reply`: another order only when the scenario has a different one).
   Evals that resume with "none" or an order id keep the picked order.
5. **After.** Re-run `order_clarify_v1`, `own_order_v1`, `refund_confirm_v2` and the smoke gate.

## Done when
- On test, items naming a product the store does not sell get a question, not a handoff; no
  decision is read on an order without the named product; controls get no extra question.
- Graph tests assert the node sequences for the clarifying reply, the filtered picker, the
  status card (switch, keep, none) and the switches off.
- `make check` passes; PROGRESS row 41 and note 41 are written.

## Not in scope
- Asking back after the customer types an order id by hand that lacks the product.
- `visualizer.html`; MCP (it stops before `after_sales`).
