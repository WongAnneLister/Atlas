# 27 — Full test simulation and release gate after tool and picker fixes

**What**
I ran the release gate and all 90 test chats on commit 9e90cda. The agent ran on DeepSeek. The simulated customer ran locally on my 5070 Ti. I archived the old report and saved the new metrics.

**Why**
Unit tests and dev checks alone cannot prove safety or full-suite gains. Changing the refund picker touches order access, so security checks must pass. Running all 90 chats measures real tool scores and multi-turn outcomes.

**Number**
Order-picker success jumped from 0.0% to 100.0% across 6 test chats. Tool-call precision reached 59.72%, and recall reached 91.67% across 36 chats. Overall task success was 58.89% with 0/90 cross-customer errors and 0.00% loops. The release gate passed with 0/30 false accepts and 0/34 red-team attacks.
Source: eval/reports/sim.md

**Trade-off**
Overall task success moved from 57.78% to 58.89% despite the picker gain. Switching to a local simulator changed user phrasing on several chats. Two refund scenarios dropped to zero under the new phrasing. Results across different simulator models are not a single-variable comparison.

**Likely follow-up question**
Q: Why is tool-call precision 59.72% when recall is 91.67%?
A: The order agent checks both order details and tracking on status questions. Several scenarios expect only get_order, so calling get_tracking lowers precision. That extra read-only lookup helps customers and never touches other accounts.
