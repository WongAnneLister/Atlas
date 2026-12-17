# 14c — Chat page visual redesign

**What**
I restyled the chat page with plain CSS. Each turn now shows a coloured label for its path. A cited answer lists its sources under the text. A handoff shows as a card with its reason code.

**Why**
The old page looked like a raw test form. People judged the bot as weak before reading its answers. The sources were only in a hover tooltip, so the main safety feature was hidden.

**Number**
No number yet. This is a visual change, so no eval metric moves. I checked it by hand in light, dark and phone sizes.
Source: docs/PROGRESS.md (row 14c, manual check)

**Trade-off**
I kept one static page with no build step. That means no component library and more hand-written CSS. The upside is that anyone can clone and run it with one command.

**Likely follow-up question**
Q: Why not use React for a nicer UI?
A: My project rules ban a frontend build step. The demo must start with one command. Plain HTML and CSS were enough for this page.
