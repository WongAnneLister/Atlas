# Eval run comparison

- Run A: `eval/runs/e2e-test-20261128-ab6c1e41-5569cbf6`
- Run A Git SHA: `ab6c1e4156c0ee5ae65fa8db5a2c2ff1a49681ec`
- Run A config hash: `0ac6025e7e48f009d0e686b8f748c2460d9148a01164c444de92a9aafb504be8`
- Run A datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run A split: test
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/e2e-test-20261129-000cce8f-4b4db6d0`
- Run B Git SHA: `000cce8f9d52f68babd7c13e8390360f1885db27`
- Run B config hash: `a40f0cebc6bbbc8ccbb8c85e375d05e40adb6ccd1b8a071d2f0f9acd56ff4d15`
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
| answers_with_any_unsupported_claim | 107 | 0 | 0.00934579 | +0.00934579 | [+0, +0.0280374] | 1 | no significant change |
| citation_validity | 120 | 0.884722 | 0.840278 | -0.0444444 | [-0.0861111, -0.00694444] | — | worse |
| claims_removed_per_answer | 107 | 0 | 0.0373832 | +0.0373832 | [+0, +0.11215] | — | no significant change |
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 120 | 0.0916667 | 0.125 | +0.0333333 | [+0, +0.075] | 0.2188 | no significant change |
| full_answer_rate | 30 | 0.866667 | 0.8 | -0.0666667 | [-0.2, +0.0666667] | 0.625 | no significant change |
| graph_mrr_at_5 | 120 | 0.977083 | 0.966667 | -0.0104167 | [-0.0313021, +0] | — | no significant change |
| graph_recall_at_5 | 120 | 0.983333 | 0.966667 | -0.0166667 | [-0.0416667, +0] | — | no significant change |
| low_grounding_handoff_rate | 108 | 0 | 0.00925926 | +0.00925926 | [+0, +0.0277778] | 1 | no significant change |
| noanswer_false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| part_recall_at_5 | 120 | 0.983333 | 0.966667 | -0.0166667 | [-0.0416667, +0] | 0.5 | no significant change |
| partial_answer_rate | 30 | 0 | 0.0333333 | +0.0333333 | [+0, +0.1] | 1 | no significant change |
| pass_rate | 150 | 0.726667 | 0.7 | -0.0266667 | [-0.06, +0] | 0.2188 | no significant change |

| Item | Accepted A | Accepted B | Handoff A | Handoff B |
|---|---:|---:|---|---|
| colloquial-1cc997ef957e8e28d10ee652483326f042a8a72e95ed28755921a47bf8899a83 | True | False | None | incomplete_evidence |
| colloquial-e740e5eb769e4a444777088b0fde717f2bb168e99d30dc179eb665cd299b6843 | True | False | None | order_not_found |
| colloquial-ef6493bab8f904337b95540adaccc5992f8c91b2ffa319996417e7ebab8a81a3 | True | False | None | low_grounding |
| cross_doc-5532f722baa093833d5d9dab02f43fe3c50b23e73482554b4ba38cadb47a7a90 | True | False | None | dependency_unavailable |
| cross_doc-a33e500413f4237e044f86cc3d52867d48ab1916e82f382e0d9091e0f163ba90 | False | True | guardrail_blocked | None |
| cross_doc-ef5f3a1c0c87efa9038a513b697f2fc8acea6534f669bed30adfbc6deee5d67d | True | False | None | unsupported_part |
| no_answer-9d2db708c5b61d98fcc8a8ddc7dee416a8c2591e475802ae4fa8fdceb6ba75a3 | False | False | incomplete_evidence | low_evidence |
