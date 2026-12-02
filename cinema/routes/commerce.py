from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from cinema.database import Database
from cinema.models.accounts import User
from cinema.models.commerce import CartItem, Order, OrderStatus, Purchase
from cinema.routes.accounts import Administrator, CurrentUser, Moderator
from cinema.routes.catalog import Filters, PositiveID
from cinema.routes.interactions import Limit, Offset
from cinema.schemas.catalog import MoviePage
from cinema.schemas.commerce import CartDetails, CartInput, OrderDetails, OrderFilters
from cinema.services.catalog import find_movies, require_movie
from cinema.services.commerce import (
    apply_admin_filters,
    cart_details,
    create_order,
    find_cart,
    lock_account,
    order_by_id,
    order_details,
    owned_movies,
)
from cinema.services.payments import cancel_payment, cancel_remote_checkout

router = APIRouter(tags=["Cart and orders"])


@router.get("/cart")
def get_cart(user: CurrentUser, db: Database) -> CartDetails:
    """Show your cart, movie genres, availability, and current prices."""
    return cart_details(db, user.id)


@router.post("/cart/items", status_code=201)
def add_to_cart(body: CartInput, user: CurrentUser, db: Database) -> CartDetails:
    """Add a movie that is available and has not already been purchased."""
    lock_account(db, user.id)
    movie = require_movie(db, body.movie_id, lock=True)
    if not movie.available or db.scalar(owned_movies(db, user.id).where(
        Purchase.movie_id == movie.id,
    )) is not None:
        raise HTTPException(409, "This movie is unavailable or already purchased")
    cart = find_cart(db, user.id, create=True)
    if db.get(CartItem, (cart.id, movie.id)):
        raise HTTPException(409, "This movie is already in your cart")
    db.add(CartItem(cart_id=cart.id, movie_id=movie.id))
    db.commit()
    return cart_details(db, user.id)


@router.delete("/cart/items/{movie_id}", status_code=204)
def remove_from_cart(movie_id: PositiveID, user: CurrentUser, db: Database):
    """Remove a movie from your cart if present."""
    lock_account(db, user.id)
    if (cart := find_cart(db, user.id)) and (item := db.get(CartItem, (cart.id, movie_id))):
        db.delete(item)
        db.commit()
    return Response(status_code=204)


@router.delete("/cart", status_code=204)
def empty_cart(user: CurrentUser, db: Database):
    """Remove all movies from your cart."""
    lock_account(db, user.id)
    if cart := find_cart(db, user.id):
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        db.commit()
    return Response(status_code=204)


@router.get("/moderation/carts/{user_id}", tags=["Moderation"])
def inspect_cart(user_id: PositiveID, admin: Administrator, db: Database) -> CartDetails:
    """View an account's cart as an administrator."""
    if db.get(User, user_id) is None:
        raise HTTPException(404, "User not found")
    return cart_details(db, user_id)


@router.post("/orders", status_code=201)
def place_order(user: CurrentUser, db: Database) -> OrderDetails:
    """Create a pending order from eligible cart items and report any excluded movie IDs."""
    order, excluded = create_order(db, user.id)
    return order_details(order, excluded)


@router.get("/orders")
def orders(user: CurrentUser, db: Database, limit: Limit = 20, offset: Offset = 0) -> list[OrderDetails]:
    """List your orders, newest first, with their status, items, and amounts."""
    records = db.scalars(select(Order).where(Order.user_id == user.id).options(
        selectinload(Order.items),
    ).order_by(Order.id.desc()).limit(limit).offset(offset))
    return [order_details(order) for order in records]


@router.get("/orders/{order_id}")
def order(order_id: PositiveID, user: CurrentUser, db: Database) -> OrderDetails:
    """Return one of your orders."""
    return order_details(order_by_id(db, order_id, user.id))


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: PositiveID, user: CurrentUser, db: Database) -> OrderDetails:
    """Cancel an unpaid order. Paid orders require a refund request."""
    lock_account(db, user.id)
    order = order_by_id(db, order_id, user.id, lock=True)
    if order.status != OrderStatus.PENDING:
        raise HTTPException(409, "Only pending orders can be canceled")
    cancel_remote_checkout(order)
    if order.checkout_session_id:
        cancel_payment(db, order)
    else:
        order.status = OrderStatus.CANCELED
    db.commit()
    return order_details(order)


@router.get("/purchases")
def purchases(db: Database, user: CurrentUser, filters: Filters) -> MoviePage:
    """Browse movies you currently own."""
    return find_movies(db, filters, movie_ids=owned_movies(db, user.id))


@router.get("/moderation/orders", tags=["Moderation"])
def inspect_orders(admin: Administrator, db: Database, filters: OrderFilters) -> list[OrderDetails]:
    """Filter all orders by account, creation date, and status as an administrator."""
    query = select(Order).options(selectinload(Order.items))
    if filters.status is not None:
        query = query.where(Order.status == filters.status)
    return [order_details(order) for order in db.scalars(apply_admin_filters(query, Order, filters))]


@router.get("/moderation/sales", tags=["Moderation"])
def sales(moderator: Moderator, db: Database) -> dict[str, int]:
    """Show the count and total value in USD cents of paid orders."""
    paid, cents = db.execute(select(func.count(), func.coalesce(func.sum(Order.total_cents), 0)).where(
        Order.status == OrderStatus.PAID,
    )).one()
    return {"paid_orders": paid, "total_cents": cents}
