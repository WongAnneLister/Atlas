# Read-only MCP server (commit 36)

Atlas can run as a [Model Context Protocol](https://modelcontextprotocol.io) server.
Another agent, such as Claude Desktop, Claude Code or an IDE assistant, can then ask Atlas
instead of guessing a policy answer itself.

## Tools

| Tool | Arguments | What it does |
|---|---|---|
| `ask_support` | `question` | Runs the **whole** compiled graph: input guard → rewrite → classify → path → evidence gate → output guard. Returns `status` (`answered` / `partial` / `handoff` / `unsupported`), the reply, numbered citations, the handoff reason, the gate result and the route. |
| `list_my_orders` | none | The bound customer's recent orders, read through the guarded `OrderService`. |
| `get_order_status` | `order_id` | One order and its tracking. Another customer's order looks the same as a missing one. |

All three tools are annotated `readOnlyHint: true`, `destructiveHint: false`.

## Why there is no `search_chunks` tool

A raw search tool would let the calling model write an answer from weak evidence.
That skips the evidence gate (AGENTS §5.2) and the no-answer guarantee.
So the server only returns replies that already went through Atlas's own checks.
When the gate fails, the client gets `status: handoff`, not chunks to improvise from.

## Read-only by construction

- The graph stops **before** the `after_sales` node (`mcp.stop_before_nodes`), so it never writes a refund request. Such a request returns `status: unsupported`.
- In a mixed question, a refund or return part does not block the rest (`planning.defer_after_sales_parts`, on only in MCP mode). The knowledge parts get a cited answer and the reply has `status: partial`, listing the refund part as unanswered. Chat keeps its old behaviour: the whole question goes to the after-sales flow.
- `read_only_settings()` turns off long-term memory, the handoff queue, human mode and online-eval writes.
- Each call uses a fresh in-memory checkpoint thread that is deleted afterwards. No conversation outlives a call.
- The customer is bound when the server starts (`--customer-id` or `ATLAS_MCP_CUSTOMER_ID`). No tool takes a customer id, so a calling model cannot switch customers. The server refuses to start for an unknown customer.

## Run it

```bash
set -a; . ./.env; set +a
make mcp CUSTOMER=CUST-0001
```

Claude Code:

```bash
claude mcp add atlas -- uv --directory /path/to/Atlas run python -m support_agent.mcp_server --customer-id CUST-0001
```

Claude Desktop (`claude_desktop_config.json`). The server does not read `.env`, so pass the `LLM_*` variables here:

```json
{
  "mcpServers": {
    "atlas": {
      "command": "uv",
      "args": ["--directory", "/path/to/Atlas", "run", "python", "-m",
               "support_agent.mcp_server", "--customer-id", "CUST-0001"],
      "env": {"LLM_PROVIDER": "...", "LLM_FAST_MODEL": "...", "LLM_MAIN_MODEL": "..."}
    }
  }
}
```

## Evaluation

- `tests/test_mcp_server.py`: offline contract tests. They cover the tool list and annotations, that no tool takes a customer id, the route through the gate on the real graph with fakes, the stop before any refund write (a mutation that removes the stop makes the test fail), thread cleanup and customer binding.
- `make eval-mcp`: sends the frozen smoke set through a real stdio MCP session and scores it with `eval.metrics.accepted`, the same acceptance rule as `make eval-smoke`. Report: `eval/reports/mcp.md`.
