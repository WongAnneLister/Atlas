# 40b — The chat page shows the path a question really takes

**What**
I fixed the path label on the chat page.
An own-order policy question now shows "Path C", not "Path B".
One small function now holds the routing rule.
The router and the label both call it.

**Why**
The classifier maps a policy question to path B, the knowledge path.
The router then sends an own-order question to path C instead.
The label read the classifier's value, so it showed the wrong path.
That is confusing in a demo, because the order picker comes from path C.

**Number**
No number yet. No eval measures this label, so I did not run one.
This fix changes a label, not an answer or a route.
A unit test checks the label for three cases.

**Trade-off**
The label now differs from the "path" field saved in the graph state.
That field still holds the intent's path, because other code reads it.
I kept the rule in one function, so the two cannot drift apart.

**Likely follow-up question**
Q: Why not just change the path field during classification?
A: Other steps use that field to mean the intent's path.
Changing it would touch routing, reports and many tests.
The label only needed the route, so I fixed it there.
