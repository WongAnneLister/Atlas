# 36 — Read-only MCP server

**What**
I made Atlas an MCP server. MCP is a standard way for one AI agent to call another tool.
It has three tools that only read: ask a question, list orders, check one order.
The question tool runs the whole Atlas graph, so every safety check still applies.

**Why**
Other agents, like Claude Desktop, can now ask Atlas instead of guessing policy answers.
The danger is a shortcut tool that returns raw search results.
Then the calling model could answer from weak evidence and skip my evidence gate.
So I only expose replies that already passed the gate, or a clear handoff.

**Number**
I sent all 70 smoke questions through a real MCP session.
No-answer false accepts stayed at 0 of 30. False rejects were 5 of 40.
The same five questions were also rejected without MCP, so MCP added none.
Source: eval/reports/mcp.md

**Trade-off**
The graph stops before the refund path, so MCP cannot start refunds or returns.
I have no safe way yet to let outside agents write refunds.
Each call also starts a fresh conversation, so there is no memory across calls.
I accepted both, because a read-only server cannot change customer data.

**Likely follow-up question**
Q: How do you stop the calling agent from reading another customer's orders?
A: The customer id is fixed when the server starts. No tool takes a customer id.
A wrong order id gets the same "not found" error as a missing order.
So the calling model cannot switch customers, even if a prompt tells it to.
