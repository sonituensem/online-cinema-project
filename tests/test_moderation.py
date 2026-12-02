def test_moderator_taxonomy_and_movie_crud(client, user_factory):
    user = user_factory("user@example.com")
    moderator = user_factory("moderator@example.com", role="moderator")
    taxonomy = "/moderation/taxonomy"
    genre = {"name": "Fiction"}
    assert client.post(f"{taxonomy}/genres", json=genre, headers=user).status_code == 403
    genre_id = client.post(f"{taxonomy}/genres", json=genre, headers=moderator).json()["id"]
    assert client.post(f"{taxonomy}/genres", json=genre, headers=moderator).status_code == 409
    assert client.put(f"{taxonomy}/genres/{genre_id}", json={"name": "Sci-fi"}, headers=moderator).status_code == 200
    assert client.get(f"{taxonomy}/genres", headers=moderator).status_code == 200
    star = client.post(f"{taxonomy}/stars", json={"name": "New Actor"}, headers=moderator).json()["id"]
    director = client.post(f"{taxonomy}/directors", json={"name": "New Director"}, headers=moderator).json()["id"]
    assert client.delete(f"{taxonomy}/certifications/1", headers=moderator).status_code == 409
    movie = {
        "name": "Beyond the Stars", "year": 2025, "time": 100, "imdb": 7.5,
        "description": "A test movie", "price": "3.50", "certification_id": 1,
        "genre_ids": [genre_id], "star_ids": [star], "director_ids": [director],
    }
    route = "/moderation/movies"
    assert client.post(route, json={**movie, "certification_id": 999}, headers=moderator).status_code == 422
    response = client.post(route, json=movie, headers=moderator)
    assert response.status_code == 201
    detail = response.json()
    assert detail["genres"] == ["Sci-fi"]
    assert detail["stars"] == ["New Actor"]
    assert client.post(route, json=movie, headers=moderator).status_code == 409
    movie_route = f"{route}/{detail['id']}"
    updated = {**movie, "price": "4.20"}
    assert client.put(movie_route, json=updated, headers=moderator).json()["price"] == "4.20"
    assert client.delete(f"{taxonomy}/genres/{genre_id}", headers=moderator).status_code == 204
    assert client.get(f"/movies/{detail['id']}").json()["genres"] == []
    assert client.delete(movie_route, headers=moderator).status_code == 204
    assert client.get(f"/movies/{detail['id']}").status_code == 404
