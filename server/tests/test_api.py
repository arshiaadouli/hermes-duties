import uuid

from .conftest import API_KEY


def new_device() -> str:
    return uuid.uuid4().hex


def send(client, title="Hello", body="World", device_id=None, **kwargs):
    payload = {"title": title, "body": body}
    if device_id is not None:
        payload["device_id"] = device_id
    return client.post("/messages", json=payload, **kwargs)


def ids(messages):
    return [m["id"] for m in messages]


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_sent_message_is_stored_and_returned(client):
    r = send(client, "Hello", "World")
    assert r.status_code == 201
    msg = r.json()
    assert msg["title"] == "Hello"
    assert msg["body"] == "World"
    assert msg["device_id"] is None
    assert msg["delivered"] == 0
    assert msg["id"] and msg["created_at"]

    stored = client.get("/messages").json()
    assert ids(stored) == [msg["id"]]
    assert stored[0]["created_at"] == msg["created_at"]


def test_device_history_has_broadcasts_and_its_own_messages_newest_first(client):
    a, b = new_device(), new_device()
    m1 = send(client, "to all").json()
    m2 = send(client, "to a", device_id=a).json()
    send(client, "to b", device_id=b)
    m4 = send(client, "to all again").json()

    history = client.get("/messages", params={"device_id": a}).json()
    assert ids(history) == [m4["id"], m2["id"], m1["id"]]


def test_history_without_device_has_only_broadcasts(client):
    send(client, "to a", device_id=new_device())
    everyone = send(client, "to all").json()
    assert ids(client.get("/messages").json()) == [everyone["id"]]


def test_history_limit(client):
    for i in range(5):
        send(client, f"m{i}")
    titles = [m["title"] for m in client.get("/messages", params={"limit": 2}).json()]
    assert titles == ["m4", "m3"]


def test_send_validation(client):
    assert send(client, title="").status_code == 422
    assert send(client, device_id="not valid!").status_code == 422


def test_api_key_protects_sending_but_not_reading(secured_client):
    assert send(secured_client).status_code == 401
    assert send(secured_client, headers={"X-API-Key": "wrong"}).status_code == 401
    assert send(secured_client, headers={"X-API-Key": API_KEY}).status_code == 201
    assert secured_client.get("/devices").status_code == 401
    assert secured_client.get("/devices", headers={"X-API-Key": API_KEY}).status_code == 200
    # The phone app reads without a key.
    assert secured_client.get("/messages").status_code == 200
