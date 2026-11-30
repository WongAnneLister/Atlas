# 35 — Self-hosted GPU KV prefix-cache benchmark

**What**
I upgraded the KV benchmark to run Atlas context strategies on a self-hosted GPU server.
It streams real multi-turn prompts built by `ContextBuilder` and `compact_history`.
It measures first-token latency and KV cache hits, cross-checked against server Prometheus counters.
I also wired the report script to render these GPU results in `context_ab.md`.

**Why**
Cloud APIs cache prompts automatically, so we could not measure a true zero-cache baseline.
We also could not see real GPU prefill speed or tail spikes on compaction turns.
Running on our own RTX 5070 Ti proves the cache win on real hardware.

**Number**
Across 60 turns per arm, `chunked` hit 57.8% KV reuse versus 0.0% uncached.
That gave 1.99x faster mean first-token time (573.6 versus 1139.7 ms) and 2.04x GPU prefill.
`sliding` dropped to 32.9% hits and slowed to 664.4 ms despite fewer total tokens.
`rolling` tied mean speed at 574.0 ms, but P95 spiked to 1132.4 versus 807.6 ms.
Source: eval/reports/context_ab.md

**Trade-off**
`chunked` sent more total tokens than `sliding` (58251 versus 44843) to freeze old blocks.
Its median first-token latency was also slightly slower than `rolling` (545.1 versus 466.6 ms).
I accepted that cost because `chunked` cut P95 tail latency and prefilled fewer uncached tokens.

**Likely follow-up question**
Q: How did you stop cache bleed between arms on the same GPU?
A: `llama-server` keeps an in-RAM prompt cache across requests even after flushing a slot.
I gave each arm a fixed-length unique customer ID inside `L1_session`.
That kept `L0_global` identical while preventing any cross-arm reuse of `L1` through `L3`.
Every per-request cached token count also matched the server `/metrics` counters to zero error.
