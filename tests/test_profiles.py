from base64 import b64decode

PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jNMAAAAAASUVORK5CYII=")


def test_profile_and_avatar(client, user_factory, monkeypatch):
    user = user_factory("profile@example.com")
    other = user_factory("other@example.com")
    profile = "/accounts/me/profile"
    avatar = "/accounts/me/avatar"
    assert client.get(profile, headers=user).json()["avatar_url"] is None
    assert client.put(profile, headers=user, json={"date_of_birth": "2999-12-01"}).status_code == 422
    data = {"first_name": " Ada ", "gender": "woman", "date_of_birth": "1994-05-02"}
    assert client.put(profile, headers=user, json=data).json()["first_name"] == "Ada"
    assert client.get(profile, headers=other).json()["first_name"] is None
    headers = {**user, "Content-Type": "image/png"}
    assert client.put(avatar, headers=headers, content=b"not an image").status_code == 415
    assert client.put(avatar, headers=headers, content=bytes(2 * 1024 * 1024 + 1)).status_code == 413
    storage = {}

    def store(_, content_type, data):
        key = f"object-{len(storage)}"
        storage[key] = (content_type, data)
        return key

    monkeypatch.setattr("cinema.routes.profiles.store_avatar", store)
    monkeypatch.setattr("cinema.routes.profiles.read_avatar", storage.__getitem__)
    monkeypatch.setattr("cinema.routes.profiles.discard_avatar", storage.pop)
    for _ in range(2):
        result = client.put(avatar, headers=headers, content=PNG)
        assert result.status_code == 200
        assert result.json()["avatar_url"] == avatar
    assert len(storage) == 1
    response = client.get(avatar, headers=user)
    assert (response.status_code, response.content) == (200, PNG)
    assert client.get(avatar, headers=other).status_code == 404
    assert client.delete(avatar, headers=user).status_code == 204
    assert client.get(avatar, headers=user).status_code == 404
    assert not storage
