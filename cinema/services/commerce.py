from datetime import UTC
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from cinema.models.accounts import User
from cinema.models.catalog import Movie
from cinema.models.commerce import (
    Cart,
    CartItem,
    Order,
    OrderItem,
    OrderStatus,
    Purchase,
)
from cinema.schemas.commerce import (
    AdminFilters,
    CartDetails,
    CartMovie,
    OrderDetails,
    OrderLine,
)


def amount(cents: int) -> Decimal:
    return Decimal(cents).scaleb(-2)


def lock_account(db: Session, user_id: int) -> None:
    if db.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise HTTPException(404, "User not found")


def find_cart(db: Session, user_id: int, *, create: bool = False) -> Cart | None:
    cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is None and create:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.flush()
    return cart


def cart_details(db: Session, user_id: int) -> CartDetails:
    movies = list(db.scalars(
        select(Movie).join(CartItem, Movie.id == CartItem.movie_id)
        .join(Cart, Cart.id == CartItem.cart_id).where(Cart.user_id == user_id)
        .options(selectinload(Movie.genres)).order_by(CartItem.added_at, Movie.id)
    ))
    return CartDetails(
        items=[CartMovie(
            movie_id=movie.id, name=movie.name, price=amount(movie.price_cents), year=movie.year,
            genres=[genre.name for genre in movie.genres], available=movie.available,
        ) for movie in movies],
        total=amount(sum(movie.price_cents for movie in movies)),
    )


def order_details(order: Order, excluded: list[int] | None = None) -> OrderDetails:
    return OrderDetails(
        id=order.id, user_id=order.user_id, created_at=order.created_at.replace(tzinfo=UTC),
        status=order.status, total=amount(order.total_cents), excluded_movies=excluded or [],
        items=[OrderLine(movie_id=line.movie_id, name=line.movie_name, price=amount(line.price_cents))
               for line in order.items],
    )


def owned_movies(db: Session, user_id: int):
    return select(Purchase.movie_id).where(Purchase.user_id == user_id, Purchase.revoked_at.is_(None))


def order_by_id(db: Session, order_id: int, user_id: int, *, lock: bool = False) -> Order:
    query = select(Order).where(Order.id == order_id, Order.user_id == user_id)
    order = db.scalar(query.with_for_update() if lock else query)
    if not order:
        raise HTTPException(404, "Order not found")
    return order


def pending_movies(movie_ids):
    return select(OrderItem.movie_id).join(Order).where(
        Order.status == OrderStatus.PENDING, OrderItem.movie_id.in_(movie_ids),
    )


def create_order(db: Session, user_id: int) -> tuple[Order, list[int]]:
    lock_account(db, user_id)
    cart = find_cart(db, user_id)
    ids = list(db.scalars(select(CartItem.movie_id).where(CartItem.cart_id == cart.id))) if cart else []
    if not ids:
        raise HTTPException(409, "Your cart is empty")
    movies = list(db.scalars(select(Movie).where(Movie.id.in_(ids)).order_by(Movie.id).with_for_update()))
    purchased = set(db.scalars(owned_movies(db, user_id)))
    eligible = [movie for movie in movies if movie.available and movie.id not in purchased]
    if not eligible:
        raise HTTPException(409, "No movies in your cart are available to purchase")
    eligible_ids = {movie.id for movie in eligible}
    if db.scalar(pending_movies(eligible_ids).where(Order.user_id == user_id).limit(1)) is not None:
        raise HTTPException(409, "One or more movies are already in a pending order")
    order = Order(user_id=user_id, total_cents=sum(movie.price_cents for movie in eligible), items=[
        OrderItem(movie_id=movie.id, movie_name=movie.name, price_cents=movie.price_cents)
        for movie in eligible
    ])
    db.add(order)
    db.commit()
    return order, sorted(set(ids) - eligible_ids)


def apply_admin_filters(query, model, filters: AdminFilters):
    if filters.user_id is not None:
        query = query.where(model.user_id == filters.user_id)
    if filters.created_from is not None:
        value = filters.created_from
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        query = query.where(model.created_at >= value)
    if filters.created_to is not None:
        value = filters.created_to
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        query = query.where(model.created_at <= value)
    return query.order_by(model.id.desc()).limit(filters.limit).offset(filters.offset)


def deletion_constraints(db: Session, movie_id: int) -> tuple[bool, bool, int]:
    purchased = db.scalar(select(Purchase.movie_id).where(Purchase.movie_id == movie_id).limit(1)) is not None
    pending = db.scalar(pending_movies([movie_id]).limit(1)) is not None
    in_carts = db.scalar(select(func.count()).select_from(CartItem).where(CartItem.movie_id == movie_id))
    return purchased, pending, in_carts


def revoke_purchases(db: Session, order_id: int, at) -> None:
    db.execute(update(Purchase).where(
        Purchase.order_id == order_id, Purchase.revoked_at.is_(None),
    ).values(revoked_at=at))
