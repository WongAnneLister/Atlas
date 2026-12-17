# 14b — Chat page starter questions

**What**
I added five starter questions above the chat box. Each one shows a different path, including an off-topic one. I also rewrote the fixed reply for off-topic messages. It now lists what the bot can do.

**Why**
People opened the page and did not know what to ask. They typed one word, like "policy". The bot then handed off or gave a flat reply. It looked dumb, even when it was working as designed.

**Number**
No number yet. This change has no eval metric. I checked it by hand: each in-scope chip took its labelled path.
Source: docs/PROGRESS.md (row 14b, manual check)

**Trade-off**
The off-topic reply is still a fixed template, with no model call. So the bot still cannot chat freely. I kept it that way on purpose. A free chat path could answer things it should not.

**Likely follow-up question**
Q: Does changing that reply affect your red-team score?
A: The red-team scorer reads the reply from the same file. So a decline still counts as a decline. I added a test for that. I did not re-run the red-team eval.
