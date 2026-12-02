from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel

from cinema.models.commerce import PaymentStatus
from cinema.schemas.commerce import AdminFilters


class CheckoutDetails(BaseModel):
    session_id: str
    checkout_url: str
    expires_at: datetime


class PaymentLine(BaseModel):
    order_item_id: int
    price: Decimal


class PaymentDetails(BaseModel):
    id: int
    order_id: int
    user_id: int
    created_at: datetime
    status: PaymentStatus
    amount: Decimal
    currency: str
    refund_requested_at: datetime | None
    items: list[PaymentLine]


class AdminPaymentFilters(AdminFilters):
    status: PaymentStatus | None = None


PaymentFilters = Annotated[AdminPaymentFilters, Query()]
