from sqlalchemy.orm import Session

from cinema.models.catalog import Movie
from cinema.models.commerce import Order, Purchase
from main import app


def add(client, user, movie_id):
    return client.post("/cart/items", headers=user, json={"movie_id": movie_id})


def test_cart_orders_and_authorization(client, user_factory):
    buyer = user_factory("buyer@example.com")
    stranger = user_factory("stranger@example.com")
    admin = user_factory("admin@example.com", role="admin")
    assert client.get("/cart").status_code == 401
    assert client.get("/cart", headers=buyer).json() == {"items": [], "total": "0.00"}
    assert client.post("/orders", headers=buyer).status_code == 409
    assert add(client, buyer, 1).status_code == 201
    assert add(client, buyer, 1).status_code == 409
    assert add(client, buyer, 2).status_code == 201
    with Session(app.state.engine) as db, db.begin():
        db.get(Movie, 2).available = False
    order = client.post("/orders", headers=buyer).json()
    assert order["total"] == "12.50"
    assert order["excluded_movies"] == [2]
    assert order["status"] == "pending"
    path = f"/orders/{order['id']}"
    assert client.post("/orders", headers=buyer).status_code == 409
    assert client.get(path, headers=stranger).status_code == 404
    assert client.get("/moderation/orders", headers=buyer).status_code == 403
    assert len(client.get("/moderation/orders?status=pending", headers=admin).json()) == 1
    assert len(client.get(f"/moderation/carts/{order['user_id']}", headers=admin).json()["items"]) == 2
    assert client.post(f"{path}/cancel", headers=buyer).json()["status"] == "canceled"
    assert client.post(f"{path}/cancel", headers=buyer).status_code == 409
    assert client.delete("/cart/items/2", headers=buyer).status_code == 204
    assert client.get("/cart", headers=buyer).json()["total"] == "12.50"
    assert client.delete("/cart", headers=buyer).status_code == 204
    assert client.get("/cart", headers=buyer).json()["items"] == []


def test_movie_deletion_checks_carts_and_sales(client, user_factory):
    buyer = user_factory("buyer@example.com")
    moderator = user_factory("moderator@example.com", role="moderator")
    assert add(client, buyer, 2).status_code == 201
    order = client.post("/orders", headers=buyer).json()
    delete = "/moderation/movies/2"
    assert client.delete(delete, headers=moderator).status_code == 409
    assert client.get(f"{delete}/deletion-check", headers=moderator).json() == {
        "purchased": False, "pending_order": True, "carts": 1,
    }
    client.post(f"/orders/{order['id']}/cancel", headers=buyer)
    assert client.delete(delete, headers=moderator).status_code == 409
    with Session(app.state.engine) as db, db.begin():
        db.get(Order, order["id"]).status = "paid"
        db.add(Purchase(user_id=order["user_id"], movie_id=2, order_id=order["id"]))
    assert client.delete(f"{delete}?confirm_cart_removal=true", headers=moderator).status_code == 409
    assert add(client, buyer, 2).status_code == 409
    assert client.get("/purchases", headers=buyer).json()["total"] == 1
    assert client.get("/moderation/sales", headers=moderator).json() == {"paid_orders": 1, "total_cents": 800}
    assert add(client, buyer, 1).status_code == 201
    assert client.delete("/moderation/movies/1?confirm_cart_removal=true", headers=moderator).status_code == 204
