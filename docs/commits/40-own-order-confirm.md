# Commit 40 — An own-order "yes" offers the refund card

**Phase 2 · After-sales · depends on: 38 (own-order check), 39 (confirmation card)** — added after v2

## Context
Commit 38 answers "Can I still return my order ORD-000001?" by reading the order and checking
the policy. It is decide-only: the reply says yes or no and writes nothing. Commit 39 added a
confirmation card before any refund request. But the own-order path skipped that card, so a
customer who heard "yes" had to ask again in a new message to start the return. That second
message goes through the classifier again and may not reach Path C.

## Task
1. **Eval first.** A new frozen version `refund_confirm_v2` (dev 33 / test 33). It keeps all 48
   `refund_confirm_v1` items unchanged and in order, and adds 18 `question_confirm` items: an
   eligibility question about the order ("Can I still return my order ...?", "Is order ... still
   eligible for a refund?", "Am I still within the return window for order ...?") whose scripted
   reply to a card is confirm. Per split, three eligible orders get two each, three others one.
   A refund should exist only for the 12 on eligible orders. New metric
   `confirmed_question_refund_created`. `eval/refund_confirm_eval.py --dataset` picks the version
   (v1 keeps its report path). Collect the baseline on the current code before the change.
2. **Route through the card.** `refund_decide` always goes to `refund_confirm`. The card rules are
   the same as in 39 (only where a write could follow). After it: confirm → `refund_act`; decline →
   `eligibility_reply`; no card shown → `eligibility_reply` for an own-order question (38's
   reply) and `refund_act` for a refund request (39's behaviour). With
   `refund.confirm_before_request` off, an own-order question stays decide-only.
3. **After.** Re-run `refund_confirm_v2` and `own_order_v1` on dev and test, the smoke release gate,
   then write `eval/reports/refund_confirm_v2.md` with before/after and paired intervals
   (`eval/reports/refund_confirm_v2_compare.md`).

## Done when
- On test, confirmed eligibility questions on eligible orders create a request; declined items
  and ineligible orders still create none.
- Graph tests assert the node sequences for own-order confirm, decline, no card, and switch off.
- `make check` passes; PROGRESS row 40 and note 40 are written.

## Not in scope
- The card text on the chat page (it already says the order can be returned and asks to start).
- `visualizer.html` and the MCP server (it stops before `after_sales`).
