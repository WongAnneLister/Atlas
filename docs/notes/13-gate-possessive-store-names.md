# 13 — The gate reads "Flipkart's" as the store Flipkart

**What**
The evidence gate now drops a possessive ending before it looks for names. "Flipkart's" is read as the store name Flipkart. Other possessive names stay names and must still appear in the evidence.

**Why**
"Flipkart's" became the made-up name "flipkart s". No source text contains that, so the gate refused a plain store question. Its score was far above the threshold.

**Number**
No number yet. I will measure it in the next commit.

**Trade-off**
The gate is a safety part, so any change needs a no-answer check. In an offline scan, no no-answer question changed its terms. Only three answerable questions did.

**Likely follow-up question**
Q: Could this let a wrong answer through?
A: Only if a no-answer question uses a possessive name found in the evidence. None does today, and the release gate checks it.
