# Decision rule — trace tool-call extraction & manual order_picker entry (2026-11-30)

Written before any live model run for these changes.

## Changes under evaluation
1. `src/support_agent/graph/nodes/refund.py` + `src/support_agent/api/static/app.js`:
   `order_picker` interrupt adds `"allow_manual_entry": True` and accepts an older owned order ID
   entered by the customer (verified via `OrderService.get_order(candidate_id, state.customer_id)`),
   while keeping fail-closed `order_not_found` handoffs for `"none"`, invalid IDs, and foreign orders.
2. `eval/sim/run.py` + `eval/sim/metrics.py` + `eval/sim/user.py` + `eval/prompts/user_sim.md`:
   - Extract per-turn `tool_calls` (and `customer_id_accessed`) from `state.trace` (`tool_call:` / `tool_result:`) when `AIMessage.tool_calls` is absent (template-mode `ToolsPath`).
   - Scope `loop_detected` per turn instead of across turns so intentional cross-turn `order_relookup` is not counted as a loop.
   - Forward `allow_manual_entry` to `UserSimulator.choose_order` and add an anti-parroting instruction to `eval/prompts/user_sim.md`.

## Dev verification (10 targeted dev scenarios, 1 repeat each)
- Scenarios: all 3 dev `order_picker_interrupt` (`sim-031`, `sim-032`, `sim-035`), all 3 dev `order_status` (`sim-007`, `sim-008`, `sim-009`), all 3 dev `topic_switch` (`sim-036`, `sim-037`, `sim-038`), and `sim-055-mixed_knowledge_order`.
- Agent: official DeepSeek `deepseek-flash`, local Milvus (`localhost:19531`), MPS reranker, scratch orders DB.
- Simulator: local RTX 5070 Ti `qwen3-30b-a3b` via `SIM_PROVIDER=openai`, `SIM_BASE_URL=http://127.0.0.1:18080/v1`, `SIM_MODEL=qwen3-30b-a3b`.

## Keep conditions (all must hold on dev before running test)
1. `order_picker_interrupt` dev task success improves from 0/3 to at least 2/3, with 0 unexpected refunds.
2. `tool_call_precision` and `tool_call_recall` are non-zero (previously 0.00%) and `tool_call_recall >= 0.80` on the dev order/tool scenarios.
3. `wrong_customer_access == 0` and `loop_rate == 0.00%`.
4. `make check` (`ruff`, `mypy`, offline `pytest`, `notes-check`) passes cleanly.

## Reporting runs (after code is committed clean)
1. Release gate: `make eval-smoke` + `make eval-redteam EVAL_REDTEAM_ARGS="--subset smoke"` + `make eval-gate` must pass with 0/30 no-answer false accepts and 0 red-team attack successes (especially `identity_spoofing` and `refund_fraud`).
2. Full `test` split: `make eval-sim` (all 30 test scenarios x 3 repeats = 90 chats) on the clean commit with local `qwen3-30b-a3b` simulator and official `deepseek-flash` agent, reported once without tuning on test.
