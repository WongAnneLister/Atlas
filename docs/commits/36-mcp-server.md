# Commit 36 — Read-only MCP server

**Phase 2 · Agent interop · depends on: 21 (guardrails), 31 (handoff), 34 (v2 shipped)** — added after v2

## Context
Other agents (Claude Desktop, Claude Code, IDE assistants) speak the Model Context Protocol (MCP).
Exposing Atlas as an MCP server lets them ask Atlas instead of guessing policy answers themselves.
The risk is a shortcut: a raw `search_chunks` tool would let the calling model answer from weak evidence,
which bypasses the evidence gate (AGENTS §5.2). This commit exposes only tools whose answers already passed Atlas's own checks.

## Task
1. Admit the official `mcp` Python SDK in AGENTS §2 and update the PRD scope row (MCP was "P2, not doing").
2. `src/support_agent/mcp_server/` with three read-only tools, all annotated `readOnlyHint`:
   - `ask_support(question)` — runs the **whole** compiled graph (input guard → classify → path → gate → output guard).
     It returns the reply, citations, handoff reason, gate result and route. It never returns raw chunks.
   - `list_my_orders()` and `get_order_status(order_id)` — read through the guarded `OrderService`.
3. Read-only by construction:
   - the graph stops **before** the `after_sales` node (refund/return), so no refund request is written;
   - the server turns off long-term memory, the handoff queue and online-eval writes;
   - every call uses a fresh in-memory thread that is deleted afterwards.
4. The customer is bound at server start (`--customer-id` or env), never taken from tool arguments.
   The server refuses to start for an unknown customer.
5. Eval first: offline contract tests (tool list, read-only annotations, customer binding, the after-sales stop,
   route assertions on the real graph with fakes), then `eval/mcp_eval.py` + `make eval-mcp`,
   which sends the frozen smoke set through a real MCP client session and reports false-accept on the no-answer items.

## Requirements
- No new knowledge path: `ask_support` must reach `gate.evaluate()` through the existing graph.
- No-answer false-accept through MCP must be 0. If it is not, report the real number.
- `make mcp` starts the stdio server; README/PROGRESS show the client config.
