"""Typed graph and intent benchmark configuration."""

from typing import Literal

from pydantic import BaseModel, Field


class IntentSettings(BaseModel):
    min_confidence: float = Field(ge=0, le=1)
    rewrite_history_turns: int = Field(gt=0)


class GraphSettings(BaseModel):
    checkpoint_backend: Literal["memory", "sqlite", "postgres"]
    checkpoint_path: str


class PlanningSettings(BaseModel):
    enabled: bool
    max_parts: int = Field(ge=2)
    min_question_marks: int = Field(ge=2)
    long_query_words: int = Field(gt=0)
    # Off for chat: a mixed question with a refund or return part runs the after-sales flow.
    # The read-only MCP server turns it on, so the knowledge parts still get answered and the
    # after-sales part is listed as unsupported instead of dropping the whole question.
    defer_after_sales_parts: bool = False
    # Commit 37: a split message with exactly one operational part (order, refund, return,
    # complaint) answers its knowledge parts first, then runs that part on its own path. When a
    # split message still falls back to one operational path, every unattempted knowledge part is
    # named in a handoff. Off restores the whole-message fallback.
    operational_parts: bool = True
    # Commit 38: a policy question about the customer's own order ("can I return what I bought
    # last week?") reads that order and checks it against the policy, without starting a return.
    # Off answers it from the policy alone, as before.
    own_order_check: bool = True


class KnowledgeSettings(BaseModel):
    partial_answers: bool
    # Drop lowest-ranked sources until the answer prompt fits its token budget, instead of
    # sending an over-budget prompt (see graph/nodes/answer_budget.py). Off only to measure it.
    fit_answer_budget: bool = True


class IntentEvalSettings(BaseModel):
    seed: int
    per_intent: int = Field(gt=0)
    extra_per_kind: int = Field(gt=0)
    bitext_holdout_fraction: float = Field(gt=0, lt=1)
    extra_drafts: str
    # Author-reviewed labels, applied by id after selection (13c).
    relabels: str = "eval/drafts/intent_relabels.yaml"
    cache_dir: str
    max_concurrency: int = Field(gt=0)
    target_accuracy: float = Field(ge=0, le=1)
