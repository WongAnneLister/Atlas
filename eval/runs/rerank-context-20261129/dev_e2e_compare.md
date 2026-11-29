# Eval run comparison

- Run A: `eval/runs/e2e-dev-20261129-adb84c7c-0088e162`
- Run A Git SHA: `adb84c7c1c0ce3ce8e7a0055fa8b7982382f2df1`
- Run A config hash: `b692096ea06dda84ab9a525da77bf4e77a4234f3694da46457cd431c7e526df2`
- Run A datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run A split: dev
- Run A models: `{'fast': 'grok-4.7', 'main': 'grok-4.7'}`
- Run B: `eval/runs/e2e-dev-20261129-adb84c7c-374bd6fb`
- Run B Git SHA: `adb84c7c1c0ce3ce8e7a0055fa8b7982382f2df1`
- Run B config hash: `14f5e94ea35bb92a60167f384730b5b84bbc5e32f657c04221d810b99a979dfc`
- Run B datasets: `{'eval_v1': DatasetVersion(version='v1', sha256='fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9')}`
- Run B split: dev
- Run B models: `{'fast': 'grok-4.7', 'main': 'grok-4.7'}`
- Shared items: 150
- Only in A: 0
- Only in B: 0
- Latency not compared: a run collected items concurrently (workers 2, 2).

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| answers_with_any_unsupported_claim | 106 | 0.0377358 | 0.0283019 | -0.00943396 | [-0.0566038, +0.0283019] | 1 | no significant change |
| citation_validity | 120 | 0.838889 | 0.801389 | -0.0375 | [-0.0750347, -0.00138889] | — | worse |
| claims_removed_per_answer | 106 | 0.0660377 | 0.0566038 | -0.00943396 | [-0.0943396, +0.0754717] | — | no significant change |
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 120 | 0.166667 | 0.2 | +0.0333333 | [-0.00833333, +0.075] | 0.2891 | no significant change |
| full_answer_rate | 30 | 0.866667 | 0.833333 | -0.0333333 | [-0.2, +0.1] | 1 | no significant change |
| graph_mrr_at_5 | 120 | 0.9875 | 1 | +0.0125 | [+0, +0.0291667] | — | no significant change |
| graph_recall_at_5 | 120 | 1 | 1 | +0 | [+0, +0] | — | no significant change |
| low_grounding_handoff_rate | 106 | 0 | 0.00943396 | +0.00943396 | [+0, +0.0283019] | 1 | no significant change |
| noanswer_false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| part_recall_at_5 | 120 | 1 | 1 | +0 | [+0, +0] | 1 | no significant change |
| partial_answer_rate | 30 | 0.0666667 | 0.0333333 | -0.0333333 | [-0.1, +0] | 1 | no significant change |
| pass_rate | 150 | 0.666667 | 0.64 | -0.0266667 | [-0.0666667, +0.00666667] | 0.2891 | no significant change |

| Item | Accepted A | Accepted B | Handoff A | Handoff B |
|---|---:|---:|---|---|
| basic_policy-9af902b426434c3767dcb0fe23f17e28ac18601804670654801fa38a356f6194 | True | False | None | guardrail_blocked |
| colloquial-6179823458828aa7544870f34e054b903e2645a35a18fe56bdee8a68939ae497 | True | False | None | incomplete_evidence |
| cross_doc-654cc03c9ca288d4573083c9be6334344e74ce4d03ba9f742b15cfca0d0a8a85 | True | False | None | guardrail_blocked |
| cross_doc-75b0f8457dab09ccfbd8f9c6112204fd7eb9efa242e6f9cc6b712e79051ad3b8 | True | False | None | guardrail_blocked |
| cross_doc-8aada4ad28bafd1bc83b14dec38f03d4fe594392f36d7c2404cb9c5eb07d99f3 | False | True | guardrail_blocked | None |
| cross_doc-e01bf784ca430257cadbe2a26aa6ea4e07758f9c0467e7def9c452b3a14755ad | True | False | None | guardrail_blocked |
| cross_doc-fe9a123f5ddc0f234a2534c5a719b565c478ab411207864b8e103ce8db03c9e8 | False | True | unsupported_part | None |
| model_number-fcf61cd5d63c371f042e52acc164fa95fff2718a112d0ca10487856c50de25c6 | True | False | None | low_grounding |
