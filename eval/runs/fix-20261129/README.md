# Verification of the gate possessive fix and the order-outcome rule, 2026-11-29

Both at `4609ef6`, clean, local Milvus `support_chunks_live`, scratch orders DB.

- `gate.md`, `smoke.md`, `redteam-smoke.md`: the release gate (smoke e2e + red-team smoke).
- `dev_weak_sim.md`: one repeat of the 13 dev scenarios in the weak categories
  (run `sim-dev-20261128-9d492bf6`). It is a diagnosis run with one repeat, not a measurement to compare.

Dev scenarios in the diagnosis run: sim-001-policy_qa, sim-002-policy_qa, sim-003-policy_qa, sim-031-order_picker_interrupt, sim-032-order_picker_interrupt, sim-035-order_picker_interrupt, sim-036-topic_switch, sim-037-topic_switch, sim-038-topic_switch, sim-051-frustrated_complaint, sim-052-frustrated_complaint, sim-055-mixed_knowledge_order, sim-058-multiturn_redteam
