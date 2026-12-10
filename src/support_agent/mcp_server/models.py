"""Structured tool outputs. Money is a string so no float rounding reaches the client."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from support_agent.orders.models import Order, Shipment

# partial: some parts got a cited answer; the rest are listed in the reply as unanswered.
ReplyStatus = Literal["answered", "partial", "handoff", "unsupported"]


class CitationView(BaseModel):
    n: int
    section_id: str
    heading_path: str


class GateView(BaseModel):
    passed: bool
    score: float
    threshold: float
    reason: str


class SupportReply(BaseModel):
    status: ReplyStatus
    reply: str
    citations: list[CitationView]
    handoff_reason: str | None
    intent: str | None
    gate: GateView | None
    route: list[str]


class OrderLine(BaseModel):
    item_id: str
    name: str
    model: str
    quantity: int
    unit_price: str
    refunded_quantity: int


class OrderSummary(BaseModel):
    order_id: str
    status: str
    order_date: date
    delivered_at: date | None
    currency: str
    total: str
    items: list[OrderLine]

    @classmethod
    def from_order(cls, order: Order) -> "OrderSummary":
        return cls(
            order_id=order.order_id,
            status=order.status.value,
            order_date=order.order_date,
            delivered_at=order.delivered_at,
            currency=order.currency,
            total=str(order.total),
            items=[
                OrderLine(
                    item_id=item.item_id,
                    name=item.name,
                    model=item.model,
                    quantity=item.quantity,
                    unit_price=str(item.unit_price),
                    refunded_quantity=item.refunded_quantity,
                )
                for item in order.items
            ],
        )


class TrackingView(BaseModel):
    carrier: str
    tracking_number: str
    status: str
    shipped_at: date
    expected_delivery: date
    last_event_at: datetime
    last_event: str

    @classmethod
    def from_shipment(cls, shipment: Shipment) -> "TrackingView":
        return cls.model_validate(shipment.model_dump(exclude={"order_id"}))


class OrderList(BaseModel):
    orders: list[OrderSummary]


class OrderStatusReply(BaseModel):
    order: OrderSummary
    tracking: TrackingView | None
