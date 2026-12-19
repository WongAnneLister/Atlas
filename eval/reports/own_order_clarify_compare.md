# Eval run comparison

- Run A: `eval/runs/own-order-all-20261219-e4de6c56-aabc2bb7`
- Run A Git SHA: `e4de6c562c367ed1c7045d4b49bd00386a1b6e11`
- Run A config hash: `23723893aa26d0a8216081b749e410d52b27a6c0b5802df52c302ecc44377fa2`
- Run A datasets: `{'own_order_v1': DatasetVersion(version='v1', sha256='89e6db3263da288d50f449f8721c17efe1a65b2c83618f6923603a9db3053cfe')}`
- Run A split: all
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/own-order-all-20261219-8b564ce9-aab08c32`
- Run B Git SHA: `8b564ce924e64c0842f1258968ebdea85d641944`
- Run B config hash: `5dad79b9c8ed7d9cc37e77ae297631b678f6cd132d643c943bdbfcfd4499cd89`
- Run B datasets: `{'own_order_v1': DatasetVersion(version='v1', sha256='89e6db3263da288d50f449f8721c17efe1a65b2c83618f6923603a9db3053cfe')}`
- Run B split: all
- Run B models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Shared items: 52
- Only in A: 0
- Only in B: 0

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| control_answered_gold | 12 | 0.916667 | 0.916667 | +0 | [+0, +0] | 1 | no significant change |
| control_hijacked | 12 | 0.0833333 | 0.0833333 | +0 | [+0, +0] | 1 | no significant change |
| order_read | 40 | 0.9 | 0.9 | +0 | [+0, +0] | 1 | no significant change |
| outcome_correct | 40 | 1 | 1 | +0 | [+0, +0] | 1 | no significant change |
| refund_created | 40 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| unverified_answer | 40 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
