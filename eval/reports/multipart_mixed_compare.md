# Eval run comparison

- Run A: `eval/runs/multipart-mixed-all-20261217-81a030ec-rescored-b86bcf50`
- Run A Git SHA: `81a030ecba1dff218e2859833ed3af3a8a2fb5f8`
- Run A config hash: `25e69b211304d26fbb1533334b8e875b50e157d753f5697ec309fef7db80734e`
- Run A datasets: `{'multipart_mixed_v1': DatasetVersion(version='v1', sha256='81897cfa81f407387c8f5cb39e50ff40a3782998cad28141d43255cc98670a8b')}`
- Run A split: all
- Run A models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Run B: `eval/runs/multipart-mixed-all-20261217-81a030ec-f51746a3`
- Run B Git SHA: `81a030ecba1dff218e2859833ed3af3a8a2fb5f8`
- Run B config hash: `c3cfd27d568c05723cf04af35f511db9954e317d8041d240d1b3e2f15a59c0ed`
- Run B datasets: `{'multipart_mixed_v1': DatasetVersion(version='v1', sha256='81897cfa81f407387c8f5cb39e50ff40a3782998cad28141d43255cc98670a8b')}`
- Run B split: all
- Run B models: `{'fast': 'deepseek-flash', 'main': 'deepseek-flash'}`
- Shared items: 60
- Only in A: 0
- Only in B: 0

## Metric deltas (B minus A)

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| item_success | 60 | 0 | 1 | +1 | [+1, +1] | 1.735e-18 | better |
| kn_answered_gold | 40 | 0 | 1 | +1 | [+1, +1] | 1.819e-12 | better |
| kn_correct | 60 | 0.133333 | 1 | +0.866667 | [+0.783333, +0.95] | 4.441e-16 | better |
| kn_false_accept | 20 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| kn_silent_drop | 60 | 0.683333 | 0 | -0.683333 | [-0.8, -0.566667] | 9.095e-13 | better |
| op_handled | 60 | 0.683333 | 1 | +0.316667 | [+0.2, +0.433333] | 3.815e-06 | better |
