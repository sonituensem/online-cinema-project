def test_reactions_ratings_and_favorites(client, user_factory):
    user = user_factory("one@example.com")
    assert client.put("/movies/1/reaction", json={"reaction": "like"}).status_code == 401
    for kind in ("like", "dislike"):
        assert client.put("/movies/1/reaction", json={"reaction": kind}, headers=user).status_code == 204
    assert client.put("/movies/1/rating", json={"score": 11}, headers=user).status_code == 422
    assert client.put("/movies/1/rating", json={"score": 8}, headers=user).status_code == 204
    assert client.get("/movies/1/engagement").json() == {
        "likes": 0, "dislikes": 1, "rating_count": 1, "average_rating": 8.0,
    }
    assert client.delete("/movies/1/reaction", headers=user).status_code == 204
    for movie in (1, 1, 2):
        assert client.put(f"/favorites/{movie}", headers=user).status_code == 204
    page = client.get("/favorites?q=forest&sort=price", headers=user).json()
    assert [item["id"] for item in page["items"]] == [2]
    assert client.delete("/favorites/1", headers=user).status_code == 204
    assert client.get("/favorites", headers=user).json()["total"] == 1


def test_replies_likes_and_notifications(client, user_factory):
    author = user_factory("author@example.com")
    reader = user_factory("reader@example.com")
    path = "/movies/1/comments"
    comment = client.post(path, json={"body": "Good movie"}, headers=author).json()
    parent_id = comment["id"]
    reply = {"body": "Agreed", "parent_id": parent_id}
    assert client.post("/movies/2/comments", json=reply, headers=reader).status_code == 404
    assert client.post(path, json=reply, headers=reader).status_code == 201
    like = f"/comments/{parent_id}/like"
    assert client.put(like, headers=author).status_code == 204
    for _ in range(2):
        assert client.put(like, headers=reader).status_code == 204
    assert client.get(path).json()[0]["likes"] == 2
    assert client.delete(like, headers=reader).status_code == 204
    assert client.get(path).json()[0]["likes"] == 1
    items = client.get("/notifications?unread=true", headers=author).json()
    assert [item["kind"] for item in items] == ["like", "reply"]
    notice = f"/notifications/{items[0]['id']}"
    assert client.patch(notice, headers=reader).status_code == 404
    assert client.patch(notice, headers=author).status_code == 204
    assert len(client.get("/notifications?unread=true", headers=author).json()) == 1
