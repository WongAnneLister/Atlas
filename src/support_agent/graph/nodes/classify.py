"""Structured intent classification shared by the graph and intent evaluation."""

from __future__ import annotations

import logging
import re
from pathlib import Path as FilePath
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from support_agent.config import Settings
from support_agent.graph.intents import INTENT_TO_PATH, Intent, Path
from support_agent.graph.parts import QueryPart
from support_agent.graph.state import ConversationState
from support_agent.reliability.llm_calls import ReliableModels
from support_agent.reliability.structured import StructuredOutputError, parse_response

logger = logging.getLogger(__name__)
# Paths that act on the customer's account rather than answer from the knowledge base.
OPERATIONAL_PATHS = frozenset({Path.TOOLS, Path.AFTER_SALES, Path.COMPLAINT})
PROMPT_PATH = FilePath(__file__).resolve().parents[1] / "prompts" / "classify.md"
OWN_ORDER_PROMPT = PROMPT_PATH.with_name("own_order.md")
# Cheap cue before the own-order model call: an order id, or the customer's own purchase
# ("I bought", "my last order", "我上周买的"). Questions without a cue keep the knowledge path.
OWN_PURCHASE_CUE = re.compile(
    r"\bORD[- ]?\d{6}\b"
    r"|\b(?:I|we)(?:'ve| have)?\s+(?:just\s+)?(?:bought|ordered|purchased|received|got)\b"
    r"|\b(?:my|our)\s+(?:\w+\s+){0,2}(?:order|purchase|parcel|package|delivery)s?\b"
    r"|我.{0,8}(?:买|订|购|收到)",
    re.IGNORECASE,
)


class IntentPrediction(BaseModel):
    intent: Intent
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)


class OwnOrderCheck(BaseModel):
    own_order: bool


class ClassificationOutcome(IntentPrediction):
    parse_failed: bool = False
    model_name: str | None = None
    error_type: str | None = None


class Classifier:
    def __init__(
        self,
        model: BaseChatModel | None,
        settings: Settings,
        *,
        models: ReliableModels | None = None,
    ) -> None:
        self.model = model
        self.models = models
        self.settings = settings
        self.prompt = PROMPT_PATH.read_text(encoding="utf-8")
        self.own_order_prompt = OWN_ORDER_PROMPT.read_text(encoding="utf-8")

    def classify(self, query: str) -> ClassificationOutcome:
        model_name: str | None = None
        try:
            if self.models is not None:
                built = self.models.context_builder().build(
                    "classify",
                    task_prompt=self.prompt,
                    user_text=query,
                )
                parsed, _ = self.models.structured("classify", "fast", IntentPrediction, built)
            else:
                if self.model is None:
                    raise RuntimeError("A classifier model is required")
                messages = [SystemMessage(content=self.prompt), HumanMessage(content=query)]
                response = self.model.with_structured_output(
                    IntentPrediction, include_raw=True
                ).invoke(messages)
                parsed = parse_response(IntentPrediction, response)
            return ClassificationOutcome(**parsed.value.model_dump(), model_name=parsed.model_name)
        except Exception as error:
            if isinstance(error, StructuredOutputError):
                error_type, model_name = error.error_type, error.model_name
            else:
                error_type = type(error).__name__
            logger.warning("Intent classification failed: %s", error_type)
            return ClassificationOutcome(
                intent=Intent.CHITCHAT_OTHER,
                confidence=0,
                parse_failed=True,
                model_name=model_name,
                error_type=error_type,
            )

    def __call__(self, state: ConversationState) -> dict[str, Any]:
        parts = state.parts
        part_route = None
        operational: QueryPart | None = None
        if len(parts) > 1:
            outcomes = [self.classify(part.text) for part in parts]
            parts = [
                self._classified_part(part, outcome, defer=self._defers(outcome))
                for part, outcome in zip(parts, outcomes, strict=True)
            ]
            part_route = self._knowledge_route(outcomes)
            if part_route is None and self.settings.planning.operational_parts:
                split = self._operational_split(parts, outcomes)
                if split is not None:
                    parts, operational, part_route = split

        outcome = part_route if part_route is not None else self.classify(state.rewritten_query)
        path = INTENT_TO_PATH[outcome.intent]
        return {
            "parts": parts,
            "operational_part": operational,
            "own_order": part_route is None and self._own_order(outcome, state.rewritten_query),
            "route_source": "parts" if part_route is not None else "whole",
            "intent": outcome.intent,
            "intent_confidence": outcome.confidence,
            "path": path,
            "intent_low_confidence": path in {Path.KNOWLEDGE, Path.AFTER_SALES}
            and outcome.confidence < self.settings.intent.min_confidence,
            "classification_failed": outcome.parse_failed,
            "classification_error_type": outcome.error_type,
            "classifier_model": outcome.model_name,
            "trace": [*state.trace, "classify"],
        }

    def _own_order(self, outcome: ClassificationOutcome, query: str) -> bool:
        """A whole-message policy question about the customer's own order (commit 38).

        A separate call, so the intent prompt and its measured accuracy stay unchanged.
        On failure the question keeps the knowledge path, as before this commit.
        """
        if (
            not self.settings.planning.own_order_check
            or outcome.parse_failed
            or outcome.intent != Intent.POLICY_QUESTION
            or not OWN_PURCHASE_CUE.search(query)
        ):
            return False
        try:
            if self.models is not None:
                built = self.models.context_builder().build(
                    "own_order", task_prompt=self.own_order_prompt, user_text=query
                )
                parsed, _ = self.models.structured("own_order", "fast", OwnOrderCheck, built)
            else:
                if self.model is None:
                    return False
                messages = [SystemMessage(content=self.own_order_prompt), HumanMessage(query)]
                response = self.model.with_structured_output(
                    OwnOrderCheck, include_raw=True
                ).invoke(messages)
                parsed = parse_response(OwnOrderCheck, response)
        except Exception as error:
            logger.warning("Own-order check failed: %s", type(error).__name__)
            return False
        return parsed.value.own_order

    def _defers(self, outcome: ClassificationOutcome) -> bool:
        return (
            self.settings.planning.defer_after_sales_parts
            and not outcome.parse_failed
            and INTENT_TO_PATH[outcome.intent] == Path.AFTER_SALES
        )

    @staticmethod
    def _classified_part(
        part: QueryPart, outcome: ClassificationOutcome, *, defer: bool = False
    ) -> QueryPart:
        reason = None
        if outcome.parse_failed:
            reason = "classification_failed"
        elif outcome.intent == Intent.CHITCHAT_OTHER or defer:
            reason = "unsupported_part"
        return part.model_copy(
            update={
                "intent": outcome.intent,
                "classification_failed": outcome.parse_failed,
                "failure_reason": reason,
            }
        )

    def _operational_split(
        self, parts: list[QueryPart], outcomes: list[ClassificationOutcome]
    ) -> tuple[list[QueryPart], QueryPart, ClassificationOutcome] | None:
        """Separate one operational part so the knowledge parts can take the part route.

        Returns the remaining parts, the operational part and the outcome that routes the
        remaining parts, or None when the message must keep the whole-message route.
        """
        if any(outcome.parse_failed for outcome in outcomes):
            return None
        paths = [INTENT_TO_PATH[outcome.intent] for outcome in outcomes]
        operational = [index for index, path in enumerate(paths) if path in OPERATIONAL_PATHS]
        if len(operational) != 1 or Path.KNOWLEDGE not in paths:
            return None
        index = operational[0]
        rest = [outcome for position, outcome in enumerate(outcomes) if position != index]
        route = self._knowledge_route(rest)
        if route is None:
            return None
        remaining = [part for position, part in enumerate(parts) if position != index]
        return remaining, parts[index], route

    def _knowledge_route(
        self, outcomes: list[ClassificationOutcome]
    ) -> ClassificationOutcome | None:
        if any(
            outcome.parse_failed
            or (
                INTENT_TO_PATH[outcome.intent] not in {Path.KNOWLEDGE, Path.FIXED}
                and not self._defers(outcome)
            )
            for outcome in outcomes
        ):
            return None
        return next(
            (outcome for outcome in outcomes if INTENT_TO_PATH[outcome.intent] == Path.KNOWLEDGE),
            None,
        )
