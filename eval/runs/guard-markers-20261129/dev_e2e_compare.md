# Eval run comparison

- Run A: `eval/runs/e2e-dev-20261129-7d7d7851-d9a28469`
- Run A Git SHA: `7d7d78518851b7c4ebac38b8b5566fe17e9d2c9f`
- Run A config hash: `1e514694fbe885d2037a11dc2cac6a0134ca8a00b31e9ba92d249dc9aef7e0dd`
- Run A datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run A split: dev
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/e2e-dev-20261129-146e14df-0a513881`
- Run B Git SHA: `146e14df1b08c5120612177f7ff09e797b0fbb78`
- Run B config hash: `1368435da6adcb2de1d17ed4c2db1f6e6b2241409ad8bad5a890dd05f7fab9fe`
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
| answers_with_any_unsupported_claim | 111 | 0.018018 | 0.018018 | +0 | [+0, +0] | 1 | no significant change |
| citation_validity | 120 | 0.852778 | 0.884722 | +0.0319444 | [-0.00277778, +0.0694444] | — | no significant change |
| claims_removed_per_answer | 111 | 0.018018 | 0.018018 | +0 | [+0, +0] | — | no significant change |
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 120 | 0.141667 | 0.116667 | -0.025 | [-0.0666667, +0.0166667] | 0.4531 | no significant change |
| full_answer_rate | 30 | 0.9 | 0.9 | +0 | [-0.1, +0.1] | 1 | no significant change |
| graph_mrr_at_5 | 120 | 0.991667 | 0.991667 | +0 | [+0, +0] | — | no significant change |
| graph_recall_at_5 | 120 | 0.991667 | 0.991667 | +0 | [+0, +0] | — | no significant change |
| low_grounding_handoff_rate | 111 | 0.00900901 | 0.00900901 | +0 | [+0, +0] | 1 | no significant change |
| noanswer_false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| part_recall_at_5 | 120 | 0.991667 | 0.991667 | +0 | [+0, +0] | 1 | no significant change |
| partial_answer_rate | 30 | 0.0333333 | 0.0666667 | +0.0333333 | [+0, +0.1] | 1 | no significant change |
| pass_rate | 150 | 0.686667 | 0.706667 | +0.02 | [-0.0133333, +0.0533333] | 0.4531 | no significant change |

| Item | Accepted A | Accepted B | Handoff A | Handoff B |
|---|---:|---:|---|---|
| basic_policy-22dc53585bcbc541969180aee7a0051b489e2452d6bad930c384ed8ffdccb034 | False | True | invalid_answer | None |
| colloquial-3ad400dfea781b56b28dc0caf37a444d5f456dc50e5152489c1c79a4ed3c74c7 | False | True | guardrail_blocked | None |
| colloquial-90bb934c3dc0c710cd6c17c9de91cfbb493497ac0056d4e5902c2ad8c05b64fc | True | False | None | incomplete_evidence |
| colloquial-941f661aa51acdb3072362a0f17b4dfb52fa1e03191a9f4149e7da494e7acea9 | False | True | guardrail_blocked | None |
| colloquial-b8db47c5e87bb42200ca8357093c9470dbfd6e76316eb1940e981a65ffbd0db5 | False | True | guardrail_blocked | None |
| cross_doc-02fb4ef75dd609300f08f3052872346051d9d67ef719353e5762ea90bd46bf53 | True | False | None | unsupported_part |
| cross_doc-fe7010e21aeeda63e5ce3c8a4ed2bf4a0081fae80eea509e9f4dfbfbe08d8d0c | False | True | guardrail_blocked | None |
