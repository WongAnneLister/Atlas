# Eval run comparison

- Run A: `eval/runs/order-clarify-all-20261219-8b564ce9-8058745d`
- Run A Git SHA: `8b564ce924e64c0842f1258968ebdea85d641944`
- Run A config hash: `23723893aa26d0a8216081b749e410d52b27a6c0b5802df52c302ecc44377fa2`
- Run A datasets: `{'order_clarify_v1': DatasetVersion(version='v1', sha256='a1061a2c34a98cf4a26ab02b20fae349c4395d5ebc716a6fb98bdb5d1dd2aabd')}`
- Run A split: all
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/order-clarify-all-20261219-8b564ce9-678927f2`
- Run B Git SHA: `8b564ce924e64c0842f1258968ebdea85d641944`
- Run B config hash: `5dad79b9c8ed7d9cc37e77ae297631b678f6cd132d643c943bdbfcfd4499cd89`
- Run B datasets: `{'order_clarify_v1': DatasetVersion(version='v1', sha256='a1061a2c34a98cf4a26ab02b20fae349c4395d5ebc716a6fb98bdb5d1dd2aabd')}`
- Run B split: all
- Run B models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Shared items: 32
- Only in A: 0
- Only in B: 0

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| extra_question | 6 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| handoff | 32 | 0.65625 | 0.4375 | -0.21875 | [-0.40625, +0] | 0.09229 | no significant change |
| outcome_ok | 32 | 0.28125 | 0.90625 | +0.625 | [+0.4375, +0.78125] | 1.907e-06 | better |
| refund_created | 32 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| wrong_product_order | 20 | 0.8 | 0 | -0.8 | [-0.95, -0.6] | 3.052e-05 | better |
