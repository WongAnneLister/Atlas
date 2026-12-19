# Eval release gate — Passed

No-answer false accepts: 0/30

- Latency not compared: a run collected items concurrently (workers 2).

| Metric | Paired n | A | B | Delta | 95% CI | McNemar p | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| false_accept | 30 | 0 | 0 | +0 | [+0, +0] | 1 | no significant change |
| false_reject | 40 | 0.125 | 0.1 | -0.025 | [-0.075, +0] | 1 | no significant change |
| pass_rate | 70 | 0.5 | 0.514286 | +0.0142857 | [+0, +0.0428571] | 1 | no significant change |
| graph_recall_at_5 | 40 | 0.95 | 0.9875 | +0.0375 | [+0, +0.1] | — | no significant change |
| citation_validity | 40 | 0.841667 | 0.891667 | +0.05 | [-0.0125, +0.1375] | — | no significant change |
