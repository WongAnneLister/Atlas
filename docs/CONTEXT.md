# Context engineering and prefix-cache design

Every LLM call in Atlas receives its prompt from one component: `ContextBuilder`
(`src/support_agent/context/builder.py`). No node concatenates chat history or pastes raw
tool outputs on its own.

## Five stability layers (`L0` to `L4`)

| Layer | Change cadence | Sections |
|---|---|---|
| `L0_global` | Never per deploy | Shared system preamble, safety rules, sorted tool names |
| `L1_session` | Once per conversation | Customer profile (populated in Commit 30) |
| `L2_compacted` | Every ~K turns | Frozen summary blocks produced by chunked compaction |
| `L3_history` | Append-only | Sanitized user and assistant turns (citations kept, raw chunks excluded) |
| `L4_turn` | Every turn | Node task instructions, current date, pinned facts, order context, compressed tool results, retrieved evidence, current user message |

**Why this exact order:** LLM providers and self-hosted engines (vLLM APC, SGLang) reuse the
KV cache of an identical prompt prefix. Any single changed byte invalidates every token after
it. Putting immutable instructions first (`L0`), session-scoped data next (`L1`), frozen
summary blocks in `L2`, append-only turns in `L3`, and all per-turn state at the end (`L4`)
maximizes prefix reuse across consecutive turns and across nodes (`rewrite`, `answer`,
`tools`, `decide`, `complaint`).

## Silent invalidators we eliminate

- No timestamps, request IDs, customer names, or feature flags in `L0_global`. Current date
  always lives in `L4_turn`.
- Deterministic serialization everywhere: `canonical_json` (`sort_keys=True`, compact
  separators) and alphabetically sorted tool names.
- Trimming happens **only inside `L4_turn`** (tool results via per-tool compressors, evidence
  lowest-rerank-first while never dropping below `good_count` chunks). If `never_trim`
  sections alone exceed budget, `ContextOverflow` triggers `HandoffReason.CONTEXT_OVERFLOW`.

## Chunked compaction and pinned facts

When `L3_history` exceeds `history_budget`, `compact_history` folds the oldest whole chunk of
`chunk_turns` atomic turns (never splitting a user/assistant pair or a tool call/result pair)
into a new immutable `SummaryBlock` appended to `L2_compacted`, compacting down to
`history_budget * low_watermark` for hysteresis. Existing summary blocks are never edited.
The summariser reuses the parent's `L0–L2` prefix verbatim, validates that every ID and number
appears in the source chunk, retries once on violation, and falls back to a deterministic
extractive summary.

Customer-visible facts (`order_id`, `model_number`, `date`, `amount`, self-corrections) are
tracked in `PinnedFacts` and rendered deterministically in `L4_turn`, so updating or
superseding a fact never invalidates the cached prefix.

## Between-turn async compaction (opt-in)

When `memory.short_term.async_compaction: true`, compaction moves off the live user turn's
critical path via `AsyncCompactionCoordinator` (`src/support_agent/memory/short_term/async_compaction.py`):

1. **Snapshot & pre-check (after SSE `done` + lease release):** reads checkpoint state, skips
   if `interrupts` is non-empty, `human_mode` is active, or active `L3_history` is still within
   `history_budget`.
2. **Lock-free summarisation:** runs `compact_history` without holding `ConversationLocks`, so
   fast follow-up messages on the same conversation never hit HTTP `409`.
3. **Short-lock optimistic CAS commit:** tries a non-blocking acquire on `ConversationLocks`
   (skipping cleanly if a user turn is active), re-reads the checkpoint, verifies
   `history_start_index`, existing block IDs, non-interrupted/non-human state, and exact message
   identity over the compacted slice, and atomically writes only `compacted_blocks` and
   `history_start_index` via `graph.update_state` (preserving any newly appended turns).
4. **Hard-ceiling inline fallback & bounds:** `rewrite` skips inline compaction below
   `history_budget * async_compaction_inline_fallback_multiplier` (default `1.5`), falling back
   inline only past the hard ceiling. Concurrent background jobs are deduplicated per
   `thread_id`, capped globally by `async_compaction_max_in_flight`, drained before lifespan
   shutdown, and tracked by `atlas_async_compaction_total{outcome=...}`.

## Provider cache adapter

`ContextBuilder` emits abstract breakpoints after `L0`, `L1`, `L2`, and `L3`.
`apply_cache_breakpoints` maps them per provider: Anthropic receives explicit `cache_control`
blocks (respecting `max_breakpoints` and `min_cacheable_tokens`, longest TTL first), while
OpenAI, DeepSeek, and non-caching providers receive plain messages.

## Trade-off and experiment results

Chunked compaction deliberately carries slightly more history tokens than aggressive per-turn
trimming, trading raw token count for prefix stability so most tokens are billed at the
provider's cache-read discount (0.1x on DeepSeek). In our four-arm A/B experiment on real
DeepSeek (`eval/reports/context_ab.md`), `chunked` achieved the highest cache hit ratio
(`84.1%`) and lowest effective input units per conversation (`1374.9` vs `2258.8` for
`sliding`, `2287.6` for `rolling`, and `5764.0` for the full-price `chunked_nocache`
counterfactual). On the dev-only `chunk_turns` sweep (4, 6, 10), `chunk_turns=6` achieved the
highest cache hit ratio (`68.9%`) and lowest effective units (`2160.5`), so the default stays
`6`.

To separate true GPU KV reuse from cloud billing counterfactuals, `make bench-kv` also measured
all four arms on a self-hosted NVIDIA GeForce RTX 5070 Ti running `llama.cpp` `llama-server`
(`qwen3-30b-a3b`, 3 conversations x 20 turns = 60 turns/arm, SSE `cached_tokens` cross-checked
against Prometheus `/metrics` to the exact token). Against true uncached prefill
(`chunked_nocache`, `0.0%` KV hit), `chunked` reused `57.8%` of prompt tokens (`59.5%`
steady-state), delivering `1.99x` faster mean TTFT (`573.6` vs `1139.7 ms`) and `2.04x` faster
GPU prompt eval (`531.0` vs `1084.1 ms`). Against `sliding`, `chunked` sent more total tokens
(`58251` vs `44843`) yet prefilled fewer uncached tokens (`24555` vs `30099`) with `57.8%` vs
`32.9%` KV hit and `1.16x` faster mean TTFT. Against `rolling`, mean TTFT was nearly tied
(`573.6` vs `574.0 ms`), but keeping frozen `L2` blocks cached cut P95 tail TTFT from `1132.4`
to `807.6 ms`.

We then tested two follow-up KV optimizations on the same RTX 5070 Ti (`eval/reports/context_ab.md`
Section 5b):
1. **Hoisting static session context to `L1_session` and shared rules to `L0_global` (shipped):**
   moving a session-bound order snapshot (`session_context`) from `L4_turn` into `L1_session` and
   keeping shared grounding rules in `L0_global` raised KV cache hit ratio from `47.6%` to `67.9%`
   (`49.3%` to `70.2%` steady-state), cut uncached GPU prefill tokens by `16685` (`40162` to
   `23477`), and sped up mean TTFT by `1.70x` (`906.0` to `532.3 ms`, P95 `1214.9` to `761.9 ms`).
2. **Moving `answer` onto the shared `L0..L3` prefix (`legacy_layout: true -> false`, rejected):**
   because `answer` already receives a standalone rewritten query and carries a ~380-token
   `answer.md` prompt, putting it behind `L3_history` invalidated `answer.md` every turn. Overall
   KV hit dropped from `65.6%` to `57.0%` (`answer` alone `71.1%` to `53.1%`) and mean TTFT slowed
   from `463.4` to `677.9 ms`, so `answer.legacy_layout` remains `true`.

- Commit 28 ContextBuilder report: [eval/reports/context.md](../eval/reports/context.md)
- Commit 29 short-term memory ablation: [eval/reports/memory_short.md](../eval/reports/memory_short.md)
- Commit 35 4-arm prefix-cache A/B report: [eval/reports/context_ab.md](../eval/reports/context_ab.md)
