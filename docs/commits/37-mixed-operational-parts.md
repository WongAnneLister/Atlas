# Commit 37 — Mixed order/refund + knowledge questions

**Phase 2 · Routing · depends on: 24 (query planning), 16 (refund flow), 36b (after-sales deferral)** — added after v2

## Context
Query planning (commit 24) splits a message into parts and gates each knowledge part on its own.
But `Classifier._knowledge_route` throws the parts away as soon as one part is operational
(order status, shipping, refund, return, complaint). The whole message then takes that one path.
A live check on 2026-12-17 showed what this costs:

- "Where is my order ORD-000012? Also, how long is the warranty on the Philips BHD510/03?"
  → Path A, the order loop fell back to knowledge with the whole message → `incomplete_evidence` handoff.
  Neither part was answered, although each one alone is.
- "I want a refund for ORD-000012. Also, how long is the warranty …?"
  → Path C ran the refund and handed off for review. The warranty question was dropped
  without a word: it was neither answered nor named in the handoff.

Safety holds (nothing is invented), but customers get fewer answers and human agents can miss a question.

## Task
1. **Eval first.** A frozen set `multipart_mixed_v1`: one operational part (five intents, real orders of the
   eval customer) plus one knowledge part from eval_v1 (answerable or no-answer), split-pure, seeded,
   half operational-first. `eval/multipart_mixed_eval.py` + `make eval-multipart-mixed` scores per item:
   - `op_handled` — the operational part ran its own path (order reply names the order; refund/return loaded
     the order; complaint handed off as a complaint);
   - `kn_correct` — an answerable knowledge part is answered with its gold citation; a no-answer part is
     handed off by name and not answered;
   - `kn_silent_drop` — the knowledge part is neither answered nor handed off (target 0);
   - `kn_false_accept` — a no-answer knowledge part got a cited answer (must stay 0);
   - `item_success` — `op_handled` and `kn_correct`.
   Collect a baseline on dev and test before any routing change.
2. **Route each part on its own** (`planning.operational_parts`, default on after the dev result):
   when a split message has exactly one operational part and at least one knowledge part, the knowledge parts
   go through the existing part route unchanged, then the operational part runs its own path on its own text.
   The two replies are merged into one reply and at most one handoff before the output guard.
   After-sales deferral for MCP (`defer_after_sales_parts`) keeps priority.
3. **No silent drops.** When a split message still falls back to one operational path (two or more
   operational parts, or a failed part classification), every knowledge part that was not attempted is named
   in a targeted handoff.

## Requirements
- No knowledge text reaches the customer without `gate.evaluate()` (AGENTS §5.2); the part route is reused as is.
- Refunds still read the order from `OrderService`; the refund side effect is unchanged.
- No-answer false accept stays 0 on `multipart_mixed_v1`, `multipart_v1` and the smoke release gate.
- Report dev and test before/after with confidence intervals; tune nothing on test.
- Graph tests assert the node sequence for each mixed route.
