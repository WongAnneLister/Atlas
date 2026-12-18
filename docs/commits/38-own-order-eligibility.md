# Commit 38 — "Can I return my order?" is checked against the order

**Phase 2 · Routing · depends on: 16 (refund flow), 24 (query planning), 37 (mixed parts)** — added after v2

## Context
On 2026-12-17 a customer (CUST-0001) asked the chat page "can I return what I bought last week?".
The classifier said `policy_question`, as `classify.md` asks ("whether a return is allowed" is
informational). The knowledge path answered "Yes … within 30 days" with a citation.
But the reply was about the customer's own purchase, and nobody read that purchase.
The gate checked the policy evidence, not the order. A confident wrong "yes" about the customer's
own order hurts the project's first claim (reliability) more than a handoff does.

## Task
1. **Eval first.** A frozen set `own_order_v1` (dev 26 / test 26):
   - `explicit`: an eligibility question naming one of the eval customer's 14 fixture orders;
   - `picker`, `picker_none`: a vague reference ("what I bought last week") that needs the order picker,
     answered with a scripted pick (a real order, or "none");
   - `control`: general return/refund questions from eval_v1 with gold sections.
   Expected outcomes reuse `eval/refund_decision_eval.py` `EXPECTED` (the author set four of them).
   `eval/own_order_eval.py` + `make eval-own-order` scores per item:
   - `unverified_answer` — an eligibility reply given without reading the order (target 0);
   - `order_read` — the order was loaded from OrderService;
   - `outcome_correct` — yes / no / handoff matches the expected outcome;
   - `refund_created` — a refund request was written although the customer only asked (target 0);
   - `control_hijacked` — a general question was routed to the order check (target 0);
   - `control_answered_gold` — a general question still cites its gold section.
   Collect a baseline on dev and test before the routing change.
2. **A slot, not an intent.** The classifier returns `own_order` with the intent. It counts only for
   a whole-message `policy_question` and only with `planning.own_order_check` on.
   No tenth intent and no relabelled gold: the customer still asks for a rule.
3. **Decide-only.** With the slot set, the graph reuses the after-sales steps (identify the order or ask
   with the picker, load it, retrieve the policy through the gate, run the checked decision). A new
   `eligibility_reply` node replies with the decision and never calls `refund_act`.
   Needs-human decisions and a picker "none" hand off.

## Requirements
- The order facts in the reply come from OrderService; reasons are the checked, cited decision reasons.
- The policy evidence still passes `gate.evaluate()`; the gate fails closed as in the refund flow.
- No refund request is created on this route.
- General policy questions keep the knowledge path; the intent holdout accuracy is re-measured.
- Report dev and test before/after; tune nothing on test.
- Graph tests assert the node sequence for yes, no, needs-human, picker and switched-off routes.

## As built (recorded after the commit)
- The slot is **not** returned with the intent. Inside the classify call it cost intent accuracy
  on the same day (0.9048 → 0.8810), so `classify.md` is unchanged. A separate fast structured
  call (`prompts/own_order.md`) runs only for a whole-message `policy_question` with an
  own-purchase cue; on failure the question keeps the knowledge path.
- Refund decision prompt `v5` and `leak_excluded_prompts`: the v4 example reason matched real
  11-day orders, so the output guard blocked those approvals as a prompt leak.
- Numbers and remaining gaps: `docs/PROGRESS.md` row 38 and `eval/reports/own_order.md`.
