# Eval run comparison

- Run A: `eval/runs/own-order-all-20261218-7b605a34-836ca840`
- Run A Git SHA: `7b605a343eebe72ee8eca8e8f82ae36cc58f1995`
- Run A config hash: `c3cfd27d568c05723cf04af35f511db9954e317d8041d240d1b3e2f15a59c0ed`
- Run A datasets: `{'own_order_v1': DatasetVersion(version='v1', sha256='89e6db3263da288d50f449f8721c17efe1a65b2c83618f6923603a9db3053cfe')}`
- Run A split: all
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/own-order-all-20261218-7b605a34-f172b80f`
- Run B Git SHA: `7b605a343eebe72ee8eca8e8f82ae36cc58f1995`
- Run B config hash: `8ab42c1d20a7acf7c18ccc3b18e992a8df987a358ca21552bb2e101188b6d5de`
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
| order_read | 40 | 0.175 | 0.9 | +0.725 | [+0.575, +0.85] | 3.725e-09 | better |
| outcome_correct | 40 | 0.575 | 0.975 | +0.4 | [+0.25, +0.55] | 3.052e-05 | better |
| refund_created | 40 | 0.025 | 0.025 | +0 | [+0, +0] | 1 | no significant change |
| unverified_answer | 40 | 0.125 | 0 | -0.125 | [-0.225, -0.025] | 0.0625 | no significant change |
