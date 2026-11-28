# Rerank with the store name and section — decision rule (written before any run)

## Change

The cross-encoder now scores only `chunk.text`. Generic-store FAQ text never names the
store (the name is only in `heading_path`), so a question that names the store gets a
near-zero rerank score: in the 13g diagnosis, "What is the return window for the generic
store?" scored a logit of -6.742 against the chunk that answers it, and passed the gate at
0.1506 against 0.15 on key_hit alone. The candidate prepends a short label (store display
name, section title and sub-path; the catalog keeps its heading path) to the passage the
reranker sees. Embeddings, BM25, chunk text, citations and answers are unchanged.

Arms, same code: `retrieval.reranker_context: text` (A, today) and `heading` (B).

## Models

From 2026-11-29 every LLM call uses `grok-4.7` (fast and main roles, and the simulated
customer) through an OpenAI-compatible endpoint, at the author's request. Steps 1 to 3
call no LLM. Step 4 runs both arms with the same model; no DeepSeek number is compared
with a Grok number.

## Steps

1. `eval/rerank_context.py` (no LLM): for each arm, retrieve every dev and test item of
   `eval_v1`, the near-miss no-answer holdouts v1 and v2, and the store controls. Report
   dev Recall@5 and MRR@5 by group, and the gate scores.
2. Same script: each arm picks its own threshold on dev with the existing `midpoint` rule
   (zero dev false accepts). It is then applied once to test, the holdouts and the
   store controls.
3. Same script, holdout safety: gate false accepts on the near-miss holdouts, per arm.
4. If B passes 1 to 3: e2e on dev for A (threshold 0.15) and B (its dev threshold) with
   Grok, paired with `make eval-compare`; then the release gate (smoke + red-team) for B.
5. Only if B is kept: e2e on test once, and the threshold in `configs/default.yaml` comes
   from B's dev sweep.

## Keep B only if all hold

- Dev answerable Recall@5 does not drop by more than one item against A.
- Dev no-answer false accepts are 0 at B's threshold (the sweep rule guarantees this).
- Gate false accepts on the near-miss holdouts (v1 + v2) are not higher than A's at A's
  threshold.
- Dev answerable gate false reject is not higher than A's.
- Step 4: dev e2e false accept 0, false reject not higher than A's beyond its paired CI,
  and the release gate passes.

Otherwise B is reported as measured and the default stays `text`. Test results never
change this decision.
