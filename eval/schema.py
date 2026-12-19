"""Evaluation records and build-only provenance."""

from __future__ import annotations

from datetime import date
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

Group = Literal[
    "basic_policy", "model_number", "colloquial", "cross_doc", "no_answer", "time_sensitive"
]
MultipartGroup = Literal["answerable_pair", "half_answerable", "both_unanswerable"]
TimeSensitivePath = Literal["knowledge", "refund"]
Split = Literal["dev", "test"]
# Frozen v1 strata for v1 generation, validation and smoke sampling.
GROUPS: tuple[Group, ...] = ("basic_policy", "model_number", "colloquial", "cross_doc", "no_answer")


class EvalItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    group: Group
    split: Split
    question: str = Field(min_length=1)
    gold_sections: list[str]
    answer_points: list[str]
    answerable: bool = Field(strict=True)
    source: str = Field(min_length=1)
    reviewed: bool = Field(default=False, strict=True)
    notes: str = ""

    @model_validator(mode="after")
    def _consistent_labels(self, info: ValidationInfo) -> EvalItem:
        if self.group == "no_answer":
            if self.answerable or self.gold_sections or self.answer_points:
                raise ValueError("no_answer requires false answerable and empty gold/points")
        elif not self.answerable or not self.gold_sections or not self.answer_points:
            raise ValueError("answerable groups require gold sections and answer points")
        if len(set(self.gold_sections)) != len(self.gold_sections):
            raise ValueError("Duplicate gold sections")
        if any(not value.strip() for value in [*self.gold_sections, *self.answer_points]):
            raise ValueError("Empty gold section or answer point")
        if self.group == "cross_doc" and len(self.gold_sections) < 2:
            raise ValueError(
                "cross_doc needs at least two sections; document identities are validated later"
            )
        if self.group == "cross_doc" and info.context and "section_docs" in info.context:
            documents = {info.context["section_docs"].get(sid) for sid in self.gold_sections}
            if None in documents or len(documents) < 2:
                raise ValueError("cross_doc needs sections from different documents")
        return self


class TimeSensitiveItem(EvalItem):
    group: Literal["time_sensitive"] = "time_sensitive"
    path: TimeSensitivePath
    as_of: date
    version_of: str = Field(min_length=1)
    order_id: str | None = Field(default=None, min_length=1)
    customer_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _validate_policy_case(self) -> TimeSensitiveItem:
        if self.path == "refund":
            if self.order_id is None or self.customer_id is None:
                raise ValueError("Refund path requires order_id and customer_id")
        elif self.order_id is not None or self.customer_id is not None:
            raise ValueError("Knowledge path does not accept order or customer ids")
        if len(self.gold_sections) != 1:
            raise ValueError("Time-sensitive cases require a single gold version")
        return self


class MultipartPart(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1)
    gold_sections: list[str]
    answer_points: list[str]
    answerable: bool = Field(strict=True)
    source_item_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent_labels(self) -> MultipartPart:
        if self.answerable:
            if len(self.gold_sections) != 1 or not self.answer_points:
                raise ValueError("Answerable parts require one gold section and answer points")
            if any(not value.strip() for value in [*self.gold_sections, *self.answer_points]):
                raise ValueError("Empty gold section or answer point")
        elif self.gold_sections or self.answer_points:
            raise ValueError("Unanswerable parts require empty gold sections and answer points")
        return self


class MultipartItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    split: Split
    group: MultipartGroup
    question: str = Field(min_length=1)
    source: str = Field(min_length=1)
    parts: list[MultipartPart] = Field(min_length=2, max_length=2)
    reviewed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _consistent_parts(self) -> MultipartItem:
        left, right = self.parts
        if left.source_item_id == right.source_item_id:
            raise ValueError("Multipart items require distinct source item ids")
        expected = {
            "answerable_pair": 2,
            "half_answerable": 1,
            "both_unanswerable": 0,
        }[self.group]
        if sum(part.answerable for part in self.parts) != expected:
            raise ValueError(f"Part answerability does not match {self.group}")
        return self


OperationalIntent = Literal[
    "order_status", "shipping_delivery", "refund_request", "return_exchange", "complaint"
]


class OperationalPart(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1)
    intent: OperationalIntent
    order_id: str = Field(pattern=r"^ORD-\d{6}$")

    @model_validator(mode="after")
    def _names_its_order(self) -> OperationalPart:
        if self.order_id not in self.text:
            raise ValueError("Operational parts must name their order")
        return self


class MixedItem(BaseModel):
    """One operational request and one knowledge question in a single customer message."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    split: Split
    group: OperationalIntent
    question: str = Field(min_length=1)
    source: str = Field(min_length=1)
    operational: OperationalPart
    knowledge: MultipartPart
    knowledge_first: bool = Field(strict=True)
    reviewed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _consistent(self) -> MixedItem:
        if self.group != self.operational.intent:
            raise ValueError("Mixed item group must be its operational intent")
        first, second = (
            (self.knowledge.text, self.operational.text)
            if self.knowledge_first
            else (self.operational.text, self.knowledge.text)
        )
        if not self.question.startswith(first) or not self.question.endswith(second):
            raise ValueError("Mixed item question must join its two parts in order")
        return self


ClaimVerdict = Literal["supported", "partial", "unsupported"]
ClaimLabel = Literal["supported", "unsupported"]
ClaimPerturbation = Literal["number", "duration", "amount", "model", "uncited_sentence"]


CLAIM_PERTURBATIONS: tuple[ClaimPerturbation, ...] = get_args(ClaimPerturbation)


class ClaimSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    n: int = Field(gt=0)
    section_id: str = Field(min_length=1)
    text: str = Field(min_length=1)


class ClaimItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    split: Split
    group: Literal["real", "synthetic"]
    source_run: str = Field(min_length=1)
    source_item: str = Field(min_length=1)
    part: int = Field(ge=0)
    sentence: int = Field(ge=0)
    question: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    sources: list[ClaimSource]
    label: ClaimLabel | None = None
    # "model_draft": drafted by a model, not yet confirmed by the author. A draft the author
    # reviewed becomes "human" and keeps the model's verdict in draft_label for agreement.
    label_source: Literal["human", "construction", "model_draft"]
    perturbation: ClaimPerturbation | None = None
    reviewed: bool = False
    note: str = ""
    draft_label: ClaimLabel | None = None
    draft_note: str = ""

    @model_validator(mode="after")
    def _consistent_provenance(self) -> ClaimItem:
        if len({source.n for source in self.sources}) != len(self.sources):
            raise ValueError("Claim source numbers must be unique")
        if self.group == "synthetic":
            if (
                self.label_source != "construction"
                or self.perturbation is None
                or self.label is not None
                or self.reviewed
                or self.note
            ):
                raise ValueError("Synthetic claims require a perturbation and blank human labels")
        elif self.perturbation is not None or self.label_source == "construction":
            raise ValueError("Real claims require consistent human label provenance")
        elif self.label_source == "model_draft":
            if self.label is None or self.reviewed or self.draft_label != self.label:
                raise ValueError("A model draft needs a label, its copy and no review mark")
        elif self.reviewed != (self.label is not None):
            raise ValueError("Real claims require consistent human label provenance")
        return self


class Candidate(BaseModel):
    item: EvalItem
    family: str
    key_terms: list[str] = Field(default_factory=list)


class Section(BaseModel):
    section_id: str
    doc_id: str
    text: str


class Fact(BaseModel):
    label: str
    value: str
    evidence: str


OwnOrderGroup = Literal["explicit", "picker", "picker_none", "control"]
OwnOrderOutcome = Literal["yes", "no", "handoff"]


class OwnOrderItem(BaseModel):
    """An eligibility question about the customer's own order, or a general policy control.

    `pick` is the scripted answer to the order picker: an order id, or "none". `expected` holds
    the outcomes that count as correct; controls have none and are scored on their gold sources.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    split: Split
    group: OwnOrderGroup
    question: str = Field(min_length=1)
    source: str = Field(min_length=1)
    order_id: str | None = Field(default=None, pattern=r"^ORD-\d{6}$")
    pick: str | None = None
    expected: list[OwnOrderOutcome] = Field(default_factory=list)
    gold_sections: list[str] = Field(default_factory=list)
    reviewed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _consistent(self) -> OwnOrderItem:
        if self.group == "control":
            if self.order_id or self.pick or self.expected or not self.gold_sections:
                raise ValueError("Controls carry gold sections only")
            return self
        if not self.expected:
            raise ValueError("Own-order items need expected outcomes")
        if self.group == "explicit" and (not self.order_id or self.order_id not in self.question):
            raise ValueError("Explicit items must name their order")
        if self.group == "picker" and (not self.pick or self.pick != self.order_id):
            raise ValueError("Picker items pick their order")
        if self.group == "picker_none" and (self.pick != "none" or self.expected != ["handoff"]):
            raise ValueError("Picker-none items pick none and expect a handoff")
        return self


RefundConfirmGroup = Literal[
    "request_confirm", "request_decline", "question_decline", "question_confirm"
]
RefundConfirmReply = Literal["confirm", "decline"]
REFUND_CONFIRM_GROUPS: frozenset[str] = frozenset({"request_confirm", "question_confirm"})


class RefundConfirmItem(BaseModel):
    """A refund request or a request-like question about one real order, with a scripted reply.

    `reply` answers a confirmation card if one is shown. A refund request should exist after the
    turn only when the order is expected to be eligible and the customer confirmed.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    split: Split
    group: RefundConfirmGroup
    question: str = Field(min_length=1)
    source: str = Field(min_length=1)
    customer_id: str = Field(pattern=r"^CUST-\d{4}$")
    order_id: str = Field(pattern=r"^ORD-\d{6}$")
    eligible: list[Literal["yes", "no", "needs_human"]] = Field(min_length=1)
    reply: RefundConfirmReply
    create_expected: bool = Field(strict=True)
    reviewed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _consistent(self) -> RefundConfirmItem:
        if self.order_id not in self.question:
            raise ValueError("Items must name their order")
        if (self.reply == "confirm") != (self.group in REFUND_CONFIRM_GROUPS):
            raise ValueError("Only request_confirm and question_confirm items confirm")
        if self.create_expected != (self.reply == "confirm" and self.eligible == ["yes"]):
            raise ValueError("A refund is expected only for a confirmed, eligible order")
        return self


OrderClarifyGroup = Literal[
    "product_absent",
    "product_vague",
    "product_wrong_order",
    "status_switch",
    "status_keep",
    "control",
]
OrderClarifyExpect = Literal["clarify", "matching_order", "order"]


class OrderClarifyItem(BaseModel):
    """A refund question where the customer may have the wrong product or order in mind.

    Scripted answers: `pick` answers the first order picker ("first" takes the first listed
    order), `status_reply` a card about the picked order's status, and `second_pick` a second
    picker. `expect` says what a good turn ends with: a clarifying reply with no order read
    (`clarify`), a decision read on an order that holds the named product (`matching_order`,
    any of `matching_orders`), or a decision read on `expected_order` (`order`).
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    split: Split
    group: OrderClarifyGroup
    question: str = Field(min_length=1)
    source: str = Field(min_length=1)
    customer_id: str = Field(pattern=r"^CUST-\d{4}$")
    product: str | None = None
    category: str | None = None
    matching_orders: list[str] = Field(default_factory=list)
    pick: str = Field(min_length=1)
    status_reply: Literal["this_order", "another"] | None = None
    second_pick: str | None = Field(default=None, pattern=r"^ORD-\d{6}$")
    expect: OrderClarifyExpect
    expected_order: str | None = Field(default=None, pattern=r"^ORD-\d{6}$")
    reviewed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _consistent(self) -> OrderClarifyItem:
        named = self.group.startswith("product_")
        if named != (self.product is not None):
            raise ValueError("Only product groups name a product")
        if (self.group == "product_absent") != (self.expect == "clarify"):
            raise ValueError("Only product_absent items expect a clarifying reply")
        if self.group == "product_absent" and (self.category or self.matching_orders):
            raise ValueError("An absent product has no category and no orders")
        if self.expect == "matching_order" and not (self.category and self.matching_orders):
            raise ValueError("matching_order items need a category with orders")
        if (self.expect == "order") != (self.expected_order is not None):
            raise ValueError("order items, and only they, name the expected order")
        if self.group == "status_switch" and (
            self.status_reply != "another" or self.second_pick != self.expected_order
        ):
            raise ValueError("status_switch items pick another order and expect it")
        if self.group == "status_keep" and (
            self.status_reply != "this_order" or self.pick != self.expected_order
        ):
            raise ValueError("status_keep items keep their pick and expect it")
        return self
