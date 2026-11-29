# Eval run comparison

- Run A: `eval/runs/e2e-dev-20261129-000cce8f-61f633ba`
- Run A Git SHA: `000cce8f9d52f68babd7c13e8390360f1885db27`
- Run A config hash: `0991373b496d28849f244c9b54f2bfd32a22d68e9bf6126b3c0d877eb1991ef5`
- Run A datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run A split: dev
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/e2e-dev-20261129-000cce8f-1fa04092`
- Run B Git SHA: `000cce8f9d52f68babd7c13e8390360f1885db27`
- Run B config hash: `20416be4eb71f8f3d556378ae271d24285733c908555c441ea25ebc40fa1998a`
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
| answers_with_any_unsupported_claim | 108 | 0.00925926 | 0.0185185 | +0.00925926 | [+0, +0.0277778] | 1 | no significant change |
| citation_validity | 120 | 0.865278 | 0.868056 | +0.00277778 | [-0.0416667, +0.0444444] | — | no significant change |
| claims_removed_per_answer | 108 | 0.00925926 | 0.0185185 | +0.00925926 | [+0, +0.0277778] | — | no significant change |
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 120 | 0.125 | 0.133333 | +0.00833333 | [-0.0416667, +0.0583333] | 1 | no significant change |
| full_answer_rate | 30 | 0.9 | 0.866667 | -0.0333333 | [-0.1, +0] | 1 | no significant change |
| graph_mrr_at_5 | 120 | 0.979167 | 0.991667 | +0.0125 | [+0, +0.0291667] | — | no significant change |
| graph_recall_at_5 | 120 | 0.991667 | 0.991667 | +0 | [+0, +0] | — | no significant change |
| low_grounding_handoff_rate | 113 | 0 | 0.0176991 | +0.0176991 | [+0, +0.0442478] | 0.5 | no significant change |
| noanswer_false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| part_recall_at_5 | 120 | 0.991667 | 0.991667 | +0 | [+0, +0] | 1 | no significant change |
| partial_answer_rate | 30 | 0.0333333 | 0.0333333 | +0 | [+0, +0] | 1 | no significant change |
| pass_rate | 150 | 0.7 | 0.693333 | -0.00666667 | [-0.0466667, +0.0333333] | 1 | no significant change |

| Item | Accepted A | Accepted B | Handoff A | Handoff B |
|---|---:|---:|---|---|
| basic_policy-01014845ca4af5576eda43f9d5a457f922ad205ecfd1a68687de7d324aa830ef | True | False | None | low_grounding |
| basic_policy-09c694295de976ad24c1a0668c21e9c7b1d92517f5be39b1bbd0bb53cd50532c | False | True | dependency_unavailable | None |
| basic_policy-39bffdbbadd1635a751cc18f4269f05c2ad608ba4565e8eca2f85d8f25dec1ab | False | True | dependency_unavailable | None |
| colloquial-01d716f80e3fa7ea307976ac2087d1e59f2173c30a39ac0819e92fcebcf5b84e | True | False | None | incomplete_evidence |
| colloquial-0766d2b528396da12df38f68d3b8da2d31fbab38df764fbad717a741b4caaf90 | True | False | None | unsupported_part |
| colloquial-68fb08ad87c1078fc4600f9aee3fc1218e4d9f65b7ae9cf60e2aca25e846087b | False | True | unsupported_part | None |
| colloquial-941f661aa51acdb3072362a0f17b4dfb52fa1e03191a9f4149e7da494e7acea9 | False | True | guardrail_blocked | None |
| colloquial-9ec57e08c1becae3a3ba61408e8cea8a5ddd260ea4cb2788b4c7df5e767e4e25 | True | False | None | dependency_unavailable |
| cross_doc-0b6ac355673107d0df969827b889c8ac8f5dd0dbc37daa3304ace598c99b99fd | True | False | None | dependency_unavailable |
| model_number-b44c3cbeb8c1164ac7e91cd44934ad88a0c722db4011de311167b37776c9ac66 | False | False | dependency_unavailable | low_grounding |
