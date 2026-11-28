# 13 — The reranker can see the store name

**What**
I added an option to put a short label before each passage the reranker scores. The label names the store and the section. I also wrote a script that compares both inputs without any LLM.

**Why**
Store FAQ text never says which store it belongs to. So a question that names the store looks unrelated to its own answer.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
The option is off, so nothing changes until the comparison is done. The cached reranker had to change too, or it would score the old text.

**Likely follow-up question**
Q: Why not add the store name to the chunk text itself?
A: That would change embeddings, citations and the index. A rerank label changes only one step.
