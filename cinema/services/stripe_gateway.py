import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime

import stripe
from fastapi import HTTPException

from cinema.models.commerce import Order

logger = logging.getLogger(__name__)
CURRENCY = "usd"


@dataclass(frozen=True)
class CheckoutSession:
    id: str
    url: str | None
    status: str
    expires_at: datetime


def stripe_client() -> stripe.StripeClient:
    key = os.getenv("STRIPE_SECRET_KEY")
    if not key:
        raise HTTPException(503, "Stripe is not configured")
    return stripe.StripeClient(key, max_network_retries=2, http_client=stripe.RequestsClient(timeout=10))


def create_checkout(order: Order) -> CheckoutSession:
    base = os.getenv("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")
    reference = {"order_id": str(order.id), "checkout_key": order.checkout_key}
    try:
        session = stripe_client().v1.checkout.sessions.create({
            "mode": "payment",
            "payment_method_types": ["card"],
            "client_reference_id": str(order.id),
            "metadata": reference,
            "payment_intent_data": {"metadata": reference},
            "success_url": f"{base}/payments/return?order_id={order.id}",
            "cancel_url": f"{base}/payments/return?order_id={order.id}",
            "line_items": [{
                "quantity": 1,
                "price_data": {
                    "currency": CURRENCY, "unit_amount": item.price_cents,
                    "product_data": {"name": item.movie_name},
                },
            } for item in order.items],
        }, options={"idempotency_key": f"checkout-{order.checkout_key}"})
    except stripe.StripeError as exc:
        logger.warning("Stripe checkout failed for order %s (%s)", order.id, type(exc).__name__)
        raise HTTPException(502, "Stripe could not create a checkout session. Try again.") from exc
    return CheckoutSession(
        session.id, session.url, session.status,
        datetime.fromtimestamp(session.expires_at, UTC).replace(tzinfo=None),
    )


def expire_checkout(session_id: str) -> None:
    sessions = stripe_client().v1.checkout.sessions
    try:
        session = sessions.retrieve(session_id)
        if session.status == "complete":
            raise HTTPException(409, "The checkout already completed")
        if session.status == "open":
            sessions.expire(session_id, options={"idempotency_key": f"expire-{session_id}"})
    except stripe.StripeError as exc:
        raise HTTPException(502, "Stripe could not cancel the checkout. Try again.") from exc


def create_refund(payment_id: int, payment_intent: str) -> tuple[str, str]:
    try:
        refund = stripe_client().v1.refunds.create(
            {"payment_intent": payment_intent},
            options={"idempotency_key": f"refund-payment-{payment_id}"},
        )
    except stripe.StripeError as exc:
        raise HTTPException(502, "Stripe could not request a refund. Try again.") from exc
    return refund.id, refund.status


def verify_event(payload: bytes, signature: str | None) -> dict:
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "Stripe webhooks are not configured")
    if not signature:
        raise HTTPException(400, "Stripe-Signature header is required")
    try:
        return stripe.Webhook.construct_event(payload, signature, secret).to_dict()
    except (ValueError, stripe.SignatureVerificationError) as exc:
        raise HTTPException(400, "Invalid Stripe webhook") from exc
