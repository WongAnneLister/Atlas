# 15 — Official model pricing and refreshed hallucination judge audit

**What**
I added DeepSeek's published token rates for deepseek-flash into the default config. I re-priced the saved 13j test run without making any new model calls. I also ran the hallucination judge on that run and updated the README table.

**Why**
The README showed price not set for conversation cost. Its hallucination audit also came from an older November 10 run. Refreshing both aligns every report and shows real dollar costs per conversation.

**Number**
Mean cost is $0.002136 for policy questions and $0.002400 for product questions. Shipping questions average $0.004316 across 6.00 calls. All 150 test conversations now carry real dollar estimates instead of price not set. The refreshed judge audit also lowered flagged answers on this same run.
Source: eval/reports/e2e.md

**Trade-off**
I used DeepSeek's standard peak cache-miss rates of $0.30 input and $1.20 output. That gives a conservative upper bound because cache hits and off-peak hours cost less. Leaving human confirmation pending takes manual time, but keeps our numbers honest.

**Likely follow-up question**
Q: Why is the human-confirmed hallucination rate still pending?
A: An agent must never invent human labels for its own answers. I exported a 32-row calibration file with both judge flags and 30 unflagged rows. Once the author labels those rows, one command computes Cohen's kappa and updates README.
