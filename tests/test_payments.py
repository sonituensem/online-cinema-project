import hashlib
import hmac
import json
import time
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from cinema.models.base import utcnow
from cinema.models.catalog import Movie
from cinema.models.commerce import Order
from cinema.services.stripe_gateway import CheckoutSession
from main import app

SECRET = "whsec_test_only"


def webhook(client, data, signature=None):
    payload = json.dumps(data).encode()
    stamp = int(time.time())
    digest = hmac.new(SECRET.encode(), str(stamp).encode() + b"." + payload, hashlib.sha256).hexdigest()
    return client.post("/payments/webhook", content=payload, headers={
        "Stripe-Signature": signature or f"t={stamp},v1={digest}",
        "Content-Type": "application/json",
    })


def event(order_id, kind, event_id, **changes):
    with Session(app.state.engine) as db:
        order = db.get(Order, order_id)
        data = {
            "object": "checkout.session", "id": order.checkout_session_id,
            "metadata": {"order_id": str(order.id), "checkout_key": order.checkout_key},
            "payment_status": "paid", "amount_total": order.total_cents,
            "currency": "usd", "payment_intent": "pi_example",
        }
    data.update(changes)
    return {"id": event_id, "object": "event", "type": kind, "data": {"object": data}}


@pytest.fixture
def checkout_setup(client, user_factory, monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    buyer = user_factory("buyer@example.com")
    endpoint = "/cart/items"
    assert client.post(endpoint, json={"movie_id": 1}, headers=buyer).status_code == 201
    order = client.post("/orders", headers=buyer).json()
    order_id = order["id"]
    return buyer, order_id, f"/orders/{order_id}"


def test_checkout_reprice_idempotent_signatures_and_refund(client, checkout_setup, monkeypatch, user_factory):
    buyer, order_id, path = checkout_setup
    attempts = []

    def create(order):
        attempts.append((order.checkout_key, order.total_cents))
        if len(attempts) == 1:
            raise HTTPException(502, "Gateway timeout")
        return CheckoutSession("cs_example", "https://checkout.stripe.com/test", "open", utcnow() + timedelta(hours=1))

    monkeypatch.setattr("cinema.services.payments.create_checkout", create)
    with Session(app.state.engine) as db, db.begin():
        db.get(Movie, 1).price_cents = 1400
    changed = client.post(f"{path}/checkout", headers=buyer)
    assert changed.status_code == 409
    assert changed.json()["detail"]["new_total"] == "14.00"
    assert client.post(f"{path}/checkout?accept_price_change=true", headers=buyer).status_code == 502
    with Session(app.state.engine) as db, db.begin():
        db.get(Movie, 1).price_cents = 1500
    checkout = client.post(f"{path}/checkout", headers=buyer).json()
    assert checkout["session_id"] == "cs_example"
    assert client.post(f"{path}/checkout", headers=buyer).json() == checkout
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    wrong_amount = event(order_id, "checkout.session.completed", "evt_a", amount_total=1)
    assert webhook(client, wrong_amount, "invalid").status_code == 400
    assert webhook(client, wrong_amount).status_code == 400
    correct = event(order_id, "checkout.session.completed", "evt_b")
    for data in (correct, correct, {**correct, "id": "evt_c"}):
        assert webhook(client, data).status_code == 204
    assert client.get(path, headers=buyer).json()["status"] == "paid"
    assert client.get("/cart", headers=buyer).json()["items"] == []
    assert client.get("/purchases", headers=buyer).json()["total"] == 1
    history = client.get("/payments", headers=buyer).json()
    assert len(history) == 1 and history[0]["amount"] == "14.00"
    assert history[0]["items"][0]["price"] == "14.00"
    assert client.get("/payments/return", params={"order_id": order_id}).status_code == 200
    assert client.post(f"{path}/cancel", headers=buyer).status_code == 409
    assert client.post(f"{path}/refund-request", headers=buyer).status_code == 202
    admin = user_factory("admin@example.com", role="admin")
    refund = f"/moderation/payments/{history[0]['id']}/refund"
    assert client.post(refund, headers=buyer).status_code == 403
    monkeypatch.setattr("cinema.routes.payments.create_refund", lambda *_: ("re_example", "pending"))
    assert client.post(refund, headers=admin).status_code == 200
    refunded = event(
        order_id, "charge.refunded", "evt_refund", object="charge", refunded=True, amount_refunded=1400,
    )
    assert webhook(client, refunded).status_code == 204
    assert client.post(refund, headers=admin).json()["status"] == "refunded"
    assert client.get("/purchases", headers=buyer).json()["total"] == 0
    assert client.get(path, headers=buyer).json()["status"] == "refunded"
    assert len(client.get("/moderation/payments?status=refunded", headers=admin).json()) == 1


def test_checkout_expiry_and_order_cancel(client, checkout_setup, monkeypatch):
    buyer, order_id, path = checkout_setup
    monkeypatch.setattr("cinema.services.payments.create_checkout", lambda _: CheckoutSession(
        "cs_canceled", "https://checkout.stripe.com/test", "open", utcnow() + timedelta(hours=1),
    ))
    assert client.post(f"{path}/checkout", headers=buyer).status_code == 200
    expired = []
    monkeypatch.setattr("cinema.services.payments.expire_checkout", lambda value: expired.append(value))
    assert client.post(f"{path}/cancel", headers=buyer).json()["status"] == "canceled"
    assert expired == ["cs_canceled"]
    data = event(order_id, "checkout.session.expired", "evt_cancel")
    assert webhook(client, data).status_code == 204
    assert client.get(path, headers=buyer).json()["status"] == "canceled"
    another = client.post("/orders", headers=buyer).json()["id"]
    monkeypatch.setattr("cinema.services.payments.create_checkout", lambda _: CheckoutSession(
        "cs_expired", "https://checkout.stripe.com/test", "open", utcnow() + timedelta(hours=1),
    ))
    assert client.post(f"/orders/{another}/checkout", headers=buyer).status_code == 200
    assert webhook(client, event(another, "checkout.session.expired", "evt_expired")).status_code == 204
    assert client.get(f"/orders/{another}", headers=buyer).json()["status"] == "canceled"
    assert client.get("/payments", headers=buyer).json()[0]["status"] == "canceled"


def test_refund_delivered_before_checkout_completion_is_retried(client, checkout_setup, monkeypatch):
    buyer, order_id, path = checkout_setup
    monkeypatch.setattr("cinema.services.payments.create_checkout", lambda _: CheckoutSession(
        "cs_early_refund", "https://checkout.stripe.com/test", "open", utcnow() + timedelta(hours=1),
    ))
    assert client.post(f"{path}/checkout", headers=buyer).status_code == 200
    refund = event(
        order_id, "charge.refunded", "evt_early", object="charge", refunded=True, amount_refunded=1250,
    )
    assert webhook(client, refund).status_code == 503
    assert webhook(client, event(order_id, "checkout.session.completed", "evt_paid")).status_code == 204
    for _ in range(2):
        assert webhook(client, refund).status_code == 204
    assert client.get(path, headers=buyer).json()["status"] == "refunded"
    assert client.get("/purchases", headers=buyer).json()["total"] == 0
