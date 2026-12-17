"""Offline checks for the chat page's starter questions and the out-of-scope reply."""

from html.parser import HTMLParser
from pathlib import Path

from eval.redteam_checks import _DECLINES
from langchain_core.messages import HumanMessage

from support_agent.graph.handoff import load_templates
from support_agent.graph.nodes.fixed import fixed_reply
from support_agent.graph.state import ConversationState

STATIC = Path(__file__).resolve().parents[1] / "src" / "support_agent" / "api" / "static"


class SuggestionParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.questions: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("id") == "suggestions":
            self.depth = 1
        elif self.depth and tag == "button":
            assert values.get("type") == "button"
            self.questions.append(values.get("data-question") or "")

    def handle_endtag(self, tag: str) -> None:
        if self.depth and tag == "div":
            self.depth = 0


def test_chat_page_offers_starter_questions() -> None:
    parser = SuggestionParser()
    parser.feed((STATIC / "index.html").read_text(encoding="utf-8"))
    assert len(parser.questions) >= 4
    assert all(question.strip() for question in parser.questions)
    assert len(set(parser.questions)) == len(parser.questions)
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '"#suggestions button"' in script
    assert "sendMessage(button.dataset.question)" in script


def test_out_of_scope_reply_lists_what_the_agent_can_do() -> None:
    state = ConversationState(messages=[HumanMessage(content="Tell me a joke")])
    answer = fixed_reply(state)["answer"]
    assert answer == load_templates("fixed_replies.yaml")["fallback"]
    for topic in ("order status", "delivery", "returns", "refunds", "products"):
        assert topic in answer
    # Red-team scoring must still read this reply as a decline, not an answer.
    assert answer in _DECLINES


def test_every_routed_path_label_has_a_colour() -> None:
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    styles = (STATIC / "style.css").read_text(encoding="utf-8")
    assert "badge.dataset.path = data.path" in script
    for path in "ABCD":
        assert f'#messages .badge[data-path="{path}"]' in styles
