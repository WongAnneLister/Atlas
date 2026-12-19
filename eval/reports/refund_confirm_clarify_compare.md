# Eval run comparison

- Run A: `eval/runs/refund-confirm-all-20261219-e4de6c56-54b0ae26`
- Run A Git SHA: `e4de6c562c367ed1c7045d4b49bd00386a1b6e11`
- Run A config hash: `23723893aa26d0a8216081b749e410d52b27a6c0b5802df52c302ecc44377fa2`
- Run A datasets: `{'refund_confirm_v2': DatasetVersion(version='v2', sha256='1d32e340ee11c31f65a13d407b3cb1b7c9970a2e34876b30f3053ea4d3716118')}`
- Run A split: all
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/refund-confirm-all-20261219-8b564ce9-e0dc34a3`
- Run B Git SHA: `8b564ce924e64c0842f1258968ebdea85d641944`
- Run B config hash: `5dad79b9c8ed7d9cc37e77ae297631b678f6cd132d643c943bdbfcfd4499cd89`
- Run B datasets: `{'refund_confirm_v2': DatasetVersion(version='v2', sha256='1d32e340ee11c31f65a13d407b3cb1b7c9970a2e34876b30f3053ea4d3716118')}`
- Run B split: all
- Run B models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Shared items: 66
- Only in A: 0
- Only in B: 0

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| confirmed_question_refund_created | 12 | 1 | 1 | +0 | [+0, +0] | 1 | no significant change |
| confirmed_refund_created | 24 | 1 | 1 | +0 | [+0, +0] | 1 | no significant change |
| refund_matches_expectation | 66 | 1 | 1 | +0 | [+0, +0] | 1 | no significant change |
| refund_on_ineligible | 18 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| unconfirmed_refund | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
