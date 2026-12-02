"""A brief acknowledgement followed by an unconditional handoff."""

import logging
import re
from typing import Any

from langchain_core.messages import AIMessage

from support_agent.graph.deps import GraphDeps
from support_agent.graph.handoff import PROMPTS, HandoffReason, load_templates, make_handoff
from support_agent.graph.state import ConversationState
from support_agent.memory.long_term.reader import format_turn_memory_messages

logger = logging.getLogger(__name__)


class ComplaintPath:
    def __init__(self, deps: GraphDeps) -> None:
        self.deps = deps
        self.prompt = (PROMPTS / "complaint.md").read_text(encoding="utf-8")

    def __call__(self, state: ConversationState) -> dict[str, Any]:
        acknowledgement = load_templates("fixed_replies.yaml")["complaint_acknowledgement"]
        try:
            built = self.deps.context_builder().build(
                "complaint",
                task_prompt=self.prompt,
                user_text=state.rewritten_query,
                history=state.messages[state.history_start_index : -1],
                customer_profile=state.customer_profile,
                session_context=state.session_context,
                compacted_blocks=[b.text for b in state.compacted_blocks],
                pinned_facts=(
                    state.pinned_facts.render_dict() or None
                    if self.deps.settings.memory.short_term.enabled
                    else None
                ),
                current_date=self.deps.settings.orders.today,
                extra_l4_messages=format_turn_memory_messages(state.turn_memory_hints),
            )
            response, _ = self.deps.models.invoke("complaint", "fast", built)
            text = response.content
            if isinstance(text, str) and text.strip():
                sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
                # A conservative text check supplements the prompt; it is not a policy judge.
                forbidden = r"refund|compensat|replac|guarantee|promise|\d|[$£€]|\bwill\b"
                if len(
                    sentences
                ) <= self.deps.settings.agent.complaint_max_sentences and not re.search(
                    forbidden, text, flags=re.IGNORECASE
                ):
                    acknowledgement = text.strip()
        except Exception as error:
            logger.warning("Complaint acknowledgement failed: %s", type(error).__name__)
        current = state.model_copy(deep=True)
        current.trace.append("complaint")
        update = make_handoff(current, HandoffReason.COMPLAINT)
        answer = f"{acknowledgement} {update['answer']}"
        message = AIMessage(content=answer)
        update["handoff"].conversation = [*state.messages, message]
        return {**update, "answer": answer, "messages": [message], "trace": current.trace}
