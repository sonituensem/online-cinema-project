from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from cinema.database import Database
from cinema.models.base import utcnow
from cinema.models.commerce import PaymentStatus
from cinema.models.payments import Payment
from cinema.routes.accounts import Administrator, CurrentUser
from cinema.routes.catalog import PositiveID
from cinema.routes.interactions import Limit, Offset
from cinema.schemas.payments import CheckoutDetails, PaymentDetails, PaymentFilters
from cinema.services.commerce import apply_admin_filters, lock_account, order_by_id
from cinema.services.payments import (
    mark_refunded,
    payment_details,
    process_stripe_event,
    start_checkout,
)
from cinema.services.stripe_gateway import create_refund, verify_event

router = APIRouter(tags=["Payments"])


@router.post("/orders/{order_id}/checkout")
def checkout(order_id: PositiveID, user: CurrentUser, db: Database, accept_price_change: bool = False) -> CheckoutDetails:
    """Revalidate prices and return a reusable Stripe Checkout URL for this order."""
    return start_checkout(db, user.id, order_id, accept_price_change)


@router.get("/payments/return")
def payment_return(order_id: int) -> dict[str, str | int]:
    """Show where to check order status after returning from Stripe."""
    return {"order_id": order_id, "message": "Check your order status to confirm the payment result."}


async def signed_event(request: Request) -> dict:
    return verify_event(await request.body(), request.headers.get("Stripe-Signature"))


@router.post("/payments/webhook", status_code=204)
def stripe_webhook(event: Annotated[dict, Depends(signed_event)], db: Database):
    """Receive signed Stripe events. Stripe can safely retry the same event."""
    process_stripe_event(db, event)
    return Response(status_code=204)


@router.get("/payments")
def payment_history(user: CurrentUser, db: Database, limit: Limit = 20, offset: Offset = 0) -> list[PaymentDetails]:
    """List your payments, amounts, line items, and refund status."""
    records = db.scalars(select(Payment).where(Payment.user_id == user.id).options(
        selectinload(Payment.items),
    ).order_by(Payment.id.desc()).limit(limit).offset(offset))
    return [payment_details(payment) for payment in records]


@router.get("/moderation/payments", tags=["Moderation"])
def inspect_payments(admin: Administrator, db: Database, filters: PaymentFilters) -> list[PaymentDetails]:
    """Filter payment history by user, dates, and status as an administrator."""
    query = select(Payment).options(selectinload(Payment.items))
    if filters.status is not None:
        query = query.where(Payment.status == filters.status)
    return [payment_details(payment) for payment in db.scalars(apply_admin_filters(query, Payment, filters))]


@router.post("/orders/{order_id}/refund-request", status_code=202)
def request_refund(order_id: PositiveID, user: CurrentUser, db: Database) -> PaymentDetails:
    """Request an administrator-approved refund for your paid order."""
    lock_account(db, user.id)
    order = order_by_id(db, order_id, user.id, lock=True)
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id))
    if not payment or payment.status != PaymentStatus.SUCCESSFUL or not payment.external_payment_id:
        raise HTTPException(409, "No refundable payment exists for this order")
    if not payment.refund_requested_at:
        payment.refund_requested_at = utcnow()
        db.commit()
    return payment_details(payment)


@router.post("/moderation/payments/{payment_id}/refund")
def approve_refund(payment_id: PositiveID, admin: Administrator, db: Database) -> PaymentDetails:
    """Approve a requested refund and submit it to Stripe."""
    owner = db.scalar(select(Payment.user_id).where(Payment.id == payment_id))
    if owner is None:
        raise HTTPException(404, "Payment not found")
    lock_account(db, owner)
    payment = db.get(Payment, payment_id)
    order = order_by_id(db, payment.order_id, owner, lock=True)
    if not payment.refund_requested_at or not payment.external_payment_id:
        raise HTTPException(409, "No refundable payment request exists")
    if payment.status == PaymentStatus.SUCCESSFUL and not payment.external_refund_id:
        refund_id, status = create_refund(payment.id, payment.external_payment_id)
        if status in ("failed", "canceled"):
            raise HTTPException(502, "Stripe did not complete the refund")
        payment.external_refund_id = refund_id
        if status == "succeeded":
            mark_refunded(db, payment, order)
        db.commit()
    return payment_details(payment)
