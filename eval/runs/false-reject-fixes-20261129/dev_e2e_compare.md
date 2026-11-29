# Eval run comparison

- Run A: `eval/runs/e2e-dev-20261129-2d82ea4f-e460a968`
- Run A Git SHA: `2d82ea4f3132c8b58deaaa66856e7e704bc0f206`
- Run A config hash: `7ced6d8f3aedffcfe807a9c1844f20e4763b3617aaec9ec6f32ed7f84ccbd9b4`
- Run A datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run A split: dev
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/e2e-dev-20261129-350916c0-62a91b54`
- Run B Git SHA: `350916c0d7bf9b0e564b9854dbea3b8a133bd923`
- Run B config hash: `3c40d475a8cf6d2fdf68895178b382348b868e269cccdef0ff965707cd153b2a`
- Run B datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run B split: dev
- Run B models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Shared items: 150
- Only in A: 0
- Only in B: 0
- Latency not compared: a run collected items concurrently (workers 3, 3).

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| answers_with_any_unsupported_claim | 112 | 0.0178571 | 0.0178571 | +0 | [+0, +0] | 1 | no significant change |
| citation_validity | 120 | 0.888889 | 0.918056 | +0.0291667 | [+0.00416667, +0.0597222] | — | better |
| claims_removed_per_answer | 112 | 0.0178571 | 0.0178571 | +0 | [+0, +0] | — | no significant change |
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 120 | 0.1 | 0.075 | -0.025 | [-0.0583333, +0] | 0.25 | no significant change |
| full_answer_rate | 30 | 0.9 | 0.933333 | +0.0333333 | [+0, +0.1] | 1 | no significant change |
| graph_mrr_at_5 | 120 | 0.991667 | 0.991667 | +0 | [+0, +0] | — | no significant change |
| graph_recall_at_5 | 120 | 0.9875 | 0.991667 | +0.00416667 | [+0, +0.0125] | — | no significant change |
| low_grounding_handoff_rate | 112 | 0.00892857 | 0.00892857 | +0 | [+0, +0] | 1 | no significant change |
| noanswer_false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| part_recall_at_5 | 120 | 0.983333 | 0.991667 | +0.00833333 | [+0, +0.025] | 1 | no significant change |
| partial_answer_rate | 30 | 0.0333333 | 0.0333333 | +0 | [+0, +0] | 1 | no significant change |
| pass_rate | 150 | 0.72 | 0.74 | +0.02 | [+0, +0.0466667] | 0.25 | no significant change |

| Item | Accepted A | Accepted B | Handoff A | Handoff B |
|---|---:|---:|---|---|
| basic_policy-22dc53585bcbc541969180aee7a0051b489e2452d6bad930c384ed8ffdccb034 | False | True | invalid_answer | None |
| colloquial-1fc19a21aefd8a21202033e65b5444dd0a32ae175f009318e433597f422d2d2a | False | True | guardrail_blocked | None |
| cross_doc-9e167a062038c11a2035ecba1584f14296dd7ae024f6dc744bfaa95a4730c80b | False | True | incomplete_evidence | None |
