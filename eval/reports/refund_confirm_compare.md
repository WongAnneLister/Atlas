# Eval run comparison

- Run A: `eval/runs/refund-confirm-all-20261218-c00feccb-7aa71236`
- Run A Git SHA: `c00feccb75d417cefbee9d7947ebbd758e8445f5`
- Run A config hash: `8ab42c1d20a7acf7c18ccc3b18e992a8df987a358ca21552bb2e101188b6d5de`
- Run A datasets: `{'refund_confirm_v1': DatasetVersion(version='v1', sha256='471f95064f77004043bb5be25eaafa949a30cb3046ab2085f1096b644820ef8b')}`
- Run A split: all
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/refund-confirm-all-20261218-c00feccb-14374fb6`
- Run B Git SHA: `c00feccb75d417cefbee9d7947ebbd758e8445f5`
- Run B config hash: `23723893aa26d0a8216081b749e410d52b27a6c0b5802df52c302ecc44377fa2`
- Run B datasets: `{'refund_confirm_v1': DatasetVersion(version='v1', sha256='471f95064f77004043bb5be25eaafa949a30cb3046ab2085f1096b644820ef8b')}`
- Run B split: all
- Run B models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Shared items: 48
- Only in A: 0
- Only in B: 0

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| confirmed_refund_created | 12 | 1 | 1 | +0 | [+0, +0] | 1 | no significant change |
| refund_matches_expectation | 48 | 0.625 | 1 | +0.375 | [+0.25, +0.520833] | 7.629e-06 | better |
| refund_on_ineligible | 12 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| unconfirmed_refund | 30 | 0.6 | 0 | -0.6 | [-0.766667, -0.4] | 7.629e-06 | better |
