from datetime import UTC

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cinema.models.accounts import User
from cinema.models.base import utcnow
from cinema.models.catalog import Movie
from cinema.models.commerce import CartItem, Order, OrderStatus, PaymentStatus, Purchase
from cinema.models.payments import Payment, PaymentItem, StripeEvent
from cinema.schemas.payments import CheckoutDetails, PaymentDetails, PaymentLine
from cinema.services.accounts import queue_email
from cinema.services.commerce import (
    amount,
    find_cart,
    lock_account,
    order_by_id,
    owned_movies,
    revoke_purchases,
)
from cinema.services.stripe_gateway import CURRENCY, create_checkout, expire_checkout

COMPLETED = {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
FAILED = {"checkout.session.expired", "checkout.session.async_payment_failed"}


def payment_details(payment: Payment) -> PaymentDetails:
    requested = payment.refund_requested_at
    return PaymentDetails(
        id=payment.id, order_id=payment.order_id, user_id=payment.user_id,
        created_at=payment.created_at.replace(tzinfo=UTC), status=payment.status,
        amount=amount(payment.amount_cents), currency=payment.currency,
        refund_requested_at=requested.replace(tzinfo=UTC) if requested else None,
        items=[PaymentLine(order_item_id=item.order_item_id, price=amount(item.price_cents))
               for item in payment.items],
    )


def checkout_response(order: Order) -> CheckoutDetails:
    if not order.checkout_url or not order.checkout_expires_at or not order.checkout_session_id:
        raise HTTPException(409, "Checkout is no longer available")
    if order.checkout_expires_at <= utcnow():
        raise HTTPException(409, "Checkout has expired. Cancel this order and create a new one.")
    return CheckoutDetails(
        session_id=order.checkout_session_id, checkout_url=order.checkout_url,
        expires_at=order.checkout_expires_at.replace(tzinfo=UTC),
    )


def freeze_checkout(db: Session, order: Order, accept_price_change: bool) -> None:
    ids = {item.movie_id for item in order.items}
    if None in ids:
        raise HTTPException(409, "An ordered movie is no longer available")
    movies = {movie.id: movie for movie in db.scalars(select(Movie).where(Movie.id.in_(ids)).order_by(
        Movie.id,
    ).with_for_update())}
    already_owned = set(db.scalars(owned_movies(db, order.user_id).where(Purchase.movie_id.in_(ids))))
    if already_owned or len(movies) != len(ids) or any(not movie.available for movie in movies.values()):
        raise HTTPException(409, "An ordered movie is unavailable or already purchased")
    total = sum(movie.price_cents for movie in movies.values())
    if len(order.items) > 100 or total > 99_999_999:
        raise HTTPException(409, "This order exceeds Checkout limits. Split it into smaller orders.")
    changes = {item.movie_id: amount(movies[item.movie_id].price_cents) for item in order.items
               if item.price_cents != movies[item.movie_id].price_cents}
    if changes and not accept_price_change:
        raise HTTPException(409, {
            "message": "Prices changed. Review the new total and confirm before starting Checkout.",
            "new_total": str(amount(total)),
            "updated_prices": {movie: str(price) for movie, price in changes.items()},
        })
    for item in order.items:
        item.price_cents = movies[item.movie_id].price_cents
    order.total_cents = total
    order.checkout_prepared_at = utcnow()


def start_checkout(db: Session, user_id: int, order_id: int, accept_price_change: bool) -> CheckoutDetails:
    lock_account(db, user_id)
    order = order_by_id(db, order_id, user_id, lock=True)
    if order.status != OrderStatus.PENDING:
        raise HTTPException(409, "Only pending orders can be paid")
    if order.checkout_session_id:
        return checkout_response(order)
    if order.checkout_prepared_at is None:
        freeze_checkout(db, order, accept_price_change)
        db.commit()
        lock_account(db, user_id)
        order = order_by_id(db, order_id, user_id, lock=True)
        if order.status != OrderStatus.PENDING:
            raise HTTPException(409, "Only pending orders can be paid")
        if order.checkout_session_id:
            return checkout_response(order)
    remote = create_checkout(order)
    order.checkout_session_id = remote.id
    order.checkout_expires_at = remote.expires_at
    order.checkout_url = remote.url if remote.status == "open" else None
    db.commit()
    return checkout_response(order)


def cancel_remote_checkout(order: Order) -> None:
    if order.checkout_prepared_at and not order.checkout_session_id:
        order.checkout_session_id = create_checkout(order).id
    if order.checkout_session_id:
        expire_checkout(order.checkout_session_id)


def mark_refunded(db: Session, payment: Payment, order: Order) -> None:
    if payment.status != PaymentStatus.REFUNDED:
        payment.status = PaymentStatus.REFUNDED
        order.status = OrderStatus.REFUNDED
        revoke_purchases(db, order.id, utcnow())


def complete_payment(db: Session, order: Order, payload: dict) -> None:
    if order.status in (OrderStatus.PAID, OrderStatus.REFUNDED):
        return
    if order.status != OrderStatus.PENDING:
        raise HTTPException(409, "Payment is incompatible with the order status")
    status = payload.get("payment_status")
    if status != "paid" and not (status == "no_payment_required" and order.total_cents == 0):
        return
    if payload.get("amount_total") != order.total_cents or payload.get("currency") != CURRENCY:
        raise HTTPException(400, "Stripe amount or currency does not match the order")
    intent = payload.get("payment_intent")
    if order.total_cents > 0 and not isinstance(intent, str):
        raise HTTPException(400, "Stripe payment intent is missing")
    movies = []
    for item in order.items:
        if item.movie_id is None:
            raise HTTPException(409, "An ordered movie no longer exists")
        movies.append(item.movie_id)
        purchase = db.get(Purchase, (order.user_id, item.movie_id))
        if purchase is None:
            db.add(Purchase(user_id=order.user_id, movie_id=item.movie_id, order_id=order.id))
        elif purchase.revoked_at is not None:
            purchase.order_id = order.id
            purchase.purchased_at = utcnow()
            purchase.revoked_at = None
        else:
            raise HTTPException(409, "An ordered movie has already been purchased")

    db.add(Payment(
        user_id=order.user_id, order_id=order.id, status=PaymentStatus.SUCCESSFUL,
        amount_cents=order.total_cents, currency=CURRENCY, external_payment_id=intent,
        items=[PaymentItem(order_item_id=item.id, price_cents=item.price_cents) for item in order.items],
    ))
    order.status = OrderStatus.PAID
    if cart := find_cart(db, order.user_id):
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.id, CartItem.movie_id.in_(movies)))
    buyer = db.get(User, order.user_id)
    queue_email(db, buyer.email, "Payment confirmation", f"Order #{order.id} paid. Total: USD {amount(order.total_cents)}.")


def cancel_payment(db: Session, order: Order) -> None:
    if order.status != OrderStatus.PENDING:
        return
    order.status = OrderStatus.CANCELED
    db.add(Payment(
        user_id=order.user_id, order_id=order.id, status=PaymentStatus.CANCELED,
        amount_cents=order.total_cents, currency=CURRENCY,
    ))


def lock_event_order(db: Session, metadata: dict) -> Order | None:
    reference = metadata.get("order_id")
    if not isinstance(reference, str) or not reference.isascii() or not reference.isdigit() or len(reference) > 19:
        return None
    order_id = int(reference)
    if order_id > 9223372036854775807:
        return None
    owner = db.scalar(select(Order.user_id).where(Order.id == order_id))
    if not owner:
        return None
    lock_account(db, owner)
    return order_by_id(db, order_id, owner, lock=True)


def apply_refund_event(db: Session, event: dict, payload: dict) -> None:
    intent = payload.get("payment_intent")
    if not intent or not payload.get("refunded"):
        return
    query = select(Payment).where(Payment.external_payment_id == intent)
    payment = db.scalar(query)
    if payment is not None:
        lock_account(db, payment.user_id)
        order = order_by_id(db, payment.order_id, payment.user_id, lock=True)
    else:
        metadata = payload.get("metadata") or {}
        order = lock_event_order(db, metadata)
        if not order or not order.checkout_prepared_at or metadata.get("checkout_key") != order.checkout_key:
            return
        payment = db.scalar(query)
        if payment is None:
            if order.status == OrderStatus.PENDING and payload.get("amount_refunded") == order.total_cents:
                raise HTTPException(503, "The payment is not recorded yet. Retry this event.")
            return

    if payload.get("amount_refunded") != payment.amount_cents or db.get(StripeEvent, event["id"]):
        return
    mark_refunded(db, payment, order)
    db.add(StripeEvent(id=event["id"], type=event["type"], order_id=order.id))
    db.commit()


def process_stripe_event(db: Session, event: dict) -> None:
    kind = event["type"]
    payload = event["data"]["object"]
    if kind == "charge.refunded":
        apply_refund_event(db, event, payload)
        return
    if kind not in COMPLETED | FAILED:
        return
    metadata = payload.get("metadata") or {}
    order = lock_event_order(db, metadata)
    if order is None:
        return
    if db.get(StripeEvent, event["id"]):
        return
    if not order.checkout_prepared_at or metadata.get("checkout_key") != order.checkout_key:
        raise HTTPException(400, "Stripe checkout reference does not match the order")
    session_id = payload.get("id")
    if not isinstance(session_id, str) or order.checkout_session_id not in (None, session_id):
        raise HTTPException(400, "Stripe checkout session does not match the order")
    order.checkout_session_id = session_id
    if kind in COMPLETED:
        complete_payment(db, order, payload)
    else:
        cancel_payment(db, order)
    db.add(StripeEvent(id=event["id"], type=kind, order_id=order.id))
    db.commit()
