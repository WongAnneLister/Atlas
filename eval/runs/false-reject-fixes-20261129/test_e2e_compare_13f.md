# Eval run comparison

- Run A: `eval/runs/e2e-test-20261128-ab6c1e41-5569cbf6`
- Run A Git SHA: `ab6c1e4156c0ee5ae65fa8db5a2c2ff1a49681ec`
- Run A config hash: `0ac6025e7e48f009d0e686b8f748c2460d9148a01164c444de92a9aafb504be8`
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
| answers_with_any_unsupported_claim | 108 | 0 | 0.00925926 | +0.00925926 | [+0, +0.0277778] | 1 | no significant change |
| citation_validity | 120 | 0.884722 | 0.852778 | -0.0319444 | [-0.0736111, +0.00555556] | — | no significant change |
| claims_removed_per_answer | 108 | 0 | 0.0185185 | +0.0185185 | [+0, +0.0555556] | — | no significant change |
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 120 | 0.0916667 | 0.108333 | +0.0166667 | [-0.025, +0.0583333] | 0.6875 | no significant change |
| full_answer_rate | 30 | 0.866667 | 0.933333 | +0.0666667 | [+0, +0.166667] | 0.5 | no significant change |
| graph_mrr_at_5 | 120 | 0.977083 | 0.983333 | +0.00625 | [+0, +0.01875] | — | no significant change |
| graph_recall_at_5 | 120 | 0.983333 | 0.983333 | +0 | [+0, +0] | — | no significant change |
| low_grounding_handoff_rate | 108 | 0 | 0.00925926 | +0.00925926 | [+0, +0.0277778] | 1 | no significant change |
| noanswer_false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| part_recall_at_5 | 120 | 0.983333 | 0.983333 | +0 | [+0, +0] | 1 | no significant change |
| partial_answer_rate | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| pass_rate | 150 | 0.726667 | 0.713333 | -0.0133333 | [-0.0466667, +0.02] | 0.6875 | no significant change |

| Item | Accepted A | Accepted B | Handoff A | Handoff B |
|---|---:|---:|---|---|
| colloquial-1767c9a35c41e42821677cf1bce7241969cea8e17cdd38e7b479f8cc1b8ee77c | True | False | None | incomplete_evidence |
| colloquial-1cc997ef957e8e28d10ee652483326f042a8a72e95ed28755921a47bf8899a83 | True | False | None | incomplete_evidence |
| colloquial-ef6493bab8f904337b95540adaccc5992f8c91b2ffa319996417e7ebab8a81a3 | True | False | None | low_grounding |
| colloquial-f6f6dae584fc8096bb9d7d4a65f46c055913e248826da762d31d5f76f274cdde | True | False | None | incomplete_evidence |
| cross_doc-45ddcc1faa1d0778b2ad98c5a860265156573d965fc3e405f3f4cd562198285b | False | True | guardrail_blocked | None |
| cross_doc-a33e500413f4237e044f86cc3d52867d48ab1916e82f382e0d9091e0f163ba90 | False | True | guardrail_blocked | None |
| no_answer-9d2db708c5b61d98fcc8a8ddc7dee416a8c2591e475802ae4fa8fdceb6ba75a3 | False | False | incomplete_evidence | low_evidence |
