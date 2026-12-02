# 35 — Prefix-sharing and L0/L1 KV hoisting optimizations

**What**
I added a frozen `session_context` slot inside `L1_session` in `ContextBuilder`.
I moved two shared grounding rules into `L0_global` and removed duplicate order context in `refund`.
I also tested moving `answer` onto the shared `L0` to `L3` prefix on my GPU.
After seeing the numbers, I shipped `L0/L1` hoisting and reverted `answer` to `legacy_layout`.

**Why**
In our first GPU run, static order facts sat in `L4_turn` and recomputed every turn.
I also thought sharing `L0` to `L3` with `answer` would cut cross-node prefill work.
Testing both ideas on real hardware separates real speedups from plausible guesses that hurt.

**Number**
Hoisting static context into `L1_session` raised KV hits from 47.6% to 67.9% (70.2% steady-state).
It saved 16685 uncached tokens (40162 down to 23477) and gave 1.70x faster mean TTFT.
Moving `answer` dropped KV hits from 65.6% to 57.0% and slowed TTFT to 677.9 ms.
Source: eval/reports/context_ab.md

**Trade-off**
Rejecting the `answer` layout change means `answer` still manages its own stateless prefix.
That is worth it because `answer.md` stays cached at the front of `answer` (71.1% hits).
DeepSeek hit a 402 balance error, so the live cloud release gate stays pending.

**Likely follow-up question**
Q: Why did sharing the `L0` to `L3` prefix make `answer` slower?
A: `answer` receives a standalone rewritten query, so it does not need `L2` or `L3` history.
Its own prompt `answer.md` is about 380 tokens long.
Placing `answer.md` behind growing `L3_history` forced the GPU to recompute it every turn.
Keeping `answer.md` first let the server reuse it from RAM cache at 71.1% hits.
