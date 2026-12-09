# MCP server eval (commit 36)

Each question went through a real MCP stdio session to `ask_support`.
Acceptance uses `eval.metrics.accepted`, the same rule as `make eval-smoke`.

- Run: `eval/runs/mcp-test-20261209-077c4f04`
- Git SHA: `077c4f046ea0b543ae0f3e08decce2463ee21642` (dirty: True)
- Config hash: `876ba254b35efaa68f37c64b2341b9ed64c1cb34e5011f5783da30fb8d3aac41`
- Models: fast=deepseek-flash, main=deepseek-flash
- Datasets: smoke v1
- Split: `test`; items: 70
- Date: 2026-12-09 03:00 UTC

| Metric | Value [95% CI] |
|---|---|
| false_accept | 0/30 · 0.00% [0.00%, 0.00%] (upper bounds: 10.0% rule of three, 11.4% Wilson) |
| false_reject | 5/40 · 12.50% [2.50%, 25.00%] |
| pass_rate | 35/70 · 50.00% [38.57%, 61.43%] |
| tool_error | 0/70 · 0.00% [0.00%, 0.00%] (upper bounds: 4.3% rule of three, 5.2% Wilson) |
| latency_p95_s | 60.5591 [55.3824, 64.4746] |

| Reply status | Count |
|---|---:|
| answered | 35 |
| handoff | 34 |
| unsupported | 1 |
