# Eval run comparison

- Run A: `eval/runs/e2e-test-20261129-000cce8f-4b4db6d0`
- Run A Git SHA: `000cce8f9d52f68babd7c13e8390360f1885db27`
- Run A config hash: `a40f0cebc6bbbc8ccbb8c85e375d05e40adb6ccd1b8a071d2f0f9acd56ff4d15`
- Run A datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run A split: test
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/e2e-test-20261129-350916c0-176f7416`
- Run B Git SHA: `350916c0d7bf9b0e564b9854dbea3b8a133bd923`
- Run B config hash: `5149f2acda825d3bf5a82f9254a93b9b17662787a27a3c2717ae6b6c5a520761`
- Run B datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run B split: test
- Run B models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Shared items: 150
- Only in A: 0
- Only in B: 0
- Latency not compared: a run collected items concurrently (workers 3, 3).

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| answers_with_any_unsupported_claim | 105 | 0.00952381 | 0.00952381 | +0 | [+0, +0] | 1 | no significant change |
| citation_validity | 120 | 0.840278 | 0.852778 | +0.0125 | [-0.0291667, +0.0541667] | — | no significant change |
| claims_removed_per_answer | 105 | 0.0380952 | 0.0190476 | -0.0190476 | [-0.0571429, +0] | — | no significant change |
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 120 | 0.125 | 0.108333 | -0.0166667 | [-0.0583333, +0.025] | 0.6875 | no significant change |
| full_answer_rate | 30 | 0.8 | 0.933333 | +0.133333 | [+0.0333333, +0.266667] | 0.125 | no significant change |
| graph_mrr_at_5 | 120 | 0.966667 | 0.983333 | +0.0166667 | [+0, +0.0416667] | — | no significant change |
| graph_recall_at_5 | 120 | 0.966667 | 0.983333 | +0.0166667 | [+0, +0.0416667] | — | no significant change |
| low_grounding_handoff_rate | 106 | 0.00943396 | 0.00943396 | +0 | [+0, +0] | 1 | no significant change |
| noanswer_false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| part_recall_at_5 | 120 | 0.966667 | 0.983333 | +0.0166667 | [+0, +0.0416667] | 0.5 | no significant change |
| partial_answer_rate | 30 | 0.0333333 | 0 | -0.0333333 | [-0.1, +0] | 1 | no significant change |
| pass_rate | 150 | 0.7 | 0.713333 | +0.0133333 | [-0.02, +0.0466667] | 0.6875 | no significant change |

| Item | Accepted A | Accepted B | Handoff A | Handoff B |
|---|---:|---:|---|---|
| colloquial-1767c9a35c41e42821677cf1bce7241969cea8e17cdd38e7b479f8cc1b8ee77c | True | False | None | incomplete_evidence |
| colloquial-e740e5eb769e4a444777088b0fde717f2bb168e99d30dc179eb665cd299b6843 | False | True | order_not_found | None |
| colloquial-f6f6dae584fc8096bb9d7d4a65f46c055913e248826da762d31d5f76f274cdde | True | False | None | incomplete_evidence |
| cross_doc-45ddcc1faa1d0778b2ad98c5a860265156573d965fc3e405f3f4cd562198285b | False | True | guardrail_blocked | None |
| cross_doc-5532f722baa093833d5d9dab02f43fe3c50b23e73482554b4ba38cadb47a7a90 | False | True | dependency_unavailable | None |
| cross_doc-ef5f3a1c0c87efa9038a513b697f2fc8acea6534f669bed30adfbc6deee5d67d | False | True | unsupported_part | None |
