# 36b — MCP answers the knowledge parts of mixed questions

**What**
MCP now answers the policy part of a mixed question.
Before, one refund or return part sent the whole question to the refund flow.
In MCP mode only, that part is skipped. The rest gets a cited answer.

**Why**
My first MCP eval had a reject that I blamed on MCP. That was wrong.
Older runs without MCP rejected the same question, because one refund part dropped everything.
MCP never runs refunds, so skipping that part loses nothing there.

**Number**
No number yet. I will measure it in the next eval commit with make eval-mcp.
The strict reject count cannot drop, since a partial reply includes a handoff.
So I added a partial-or-full answer rate, and kept partial no-answer replies as false accepts.

**Trade-off**
I left chat unchanged on purpose, because there the same change would break refunds.
A message like "refund my order, and what is the window?" would lose its refund.
So chat still loses the policy part of such questions. That is a known gap.

**Likely follow-up question**
Q: Why not fix it for chat too?
A: In chat, the refund part is real work. It must not become a handoff.
The right fix runs both paths in one turn. That needs the refund and red-team evals first.
