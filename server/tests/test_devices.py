import time
from datetime import datetime

import pytest
from starlette.websockets import WebSocketDisconnect

from .conftest import API_KEY, register

A = "device-aaaa-0001"
B = "device-bbbb-0002"



def listed(client):
    return {d["id"]: d for d in client.get("/devices").json()}


def test_register_stores_device_and_lists_it(client):
    r = register(client, A, push_token="tok-a")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == A
    assert body["platform"] == "android"
    assert body["can_push"] is True
    assert "push_token" not in body

    device = listed(client)[A]
    assert device["can_push"] is True
    assert "push_token" not in device and "online" not in device


def test_register_again_moves_last_seen_keeps_first_seen(client):
    first = register(client, A, push_token="tok-a").json()
    time.sleep(0.01)
    second = register(client, A, push_token="tok-a").json()
    assert second["first_seen"] == first["first_seen"]
    assert datetime.fromisoformat(second["last_seen"]) > datetime.fromisoformat(first["last_seen"])


def test_null_token_clears_and_omitted_token_keeps(client):
    register(client, A, push_token="tok-a")
    assert register(client, A).json()["can_push"] is True  # left out: keep what's stored
    assert register(client, A, push_token=None).json()["can_push"] is False  # null: clear


def test_device_without_token_is_still_listed(client):
    assert register(client, A, push_token=None).json()["can_push"] is False
    assert listed(client)[A]["can_push"] is False


def test_token_moves_to_the_device_that_registered_it_last(client):
    register(client, A, push_token="same")
    register(client, B, push_token="same")
    devices = listed(client)
    assert (devices[A]["can_push"], devices[B]["can_push"]) == (False, True)


def test_ios_registration_stores_apns_environment(client, raw_db):
    register(client, A, platform="ios", push_token="t", apns_environment="development")
    stored = raw_db.devices.find_one({"_id": A})
    assert stored["platform"] == "ios"
    assert stored["push_token"] == "t"
    assert stored["apns_environment"] == "development"


@pytest.mark.parametrize(
    "path_id, body",
    [
        ("bad id!", {"platform": "android"}),
        ("short", {"platform": "android"}),
        (A, {}),
        (A, {"platform": "web"}),
        (A, {"platform": "android", "push_token": ""}),
        (A, {"platform": "android", "push_token": "x" * 4097}),
        (A, {"platform": "ios", "apns_environment": "staging"}),
    ],
)
def test_register_validation(client, path_id, body):
    assert client.put(f"/devices/{path_id}", json=body).status_code == 422


def test_registration_needs_no_api_key(secured_client):
    assert register(secured_client, A, push_token="t").status_code == 200
    assert secured_client.get("/devices").status_code == 401
    assert secured_client.get("/devices", headers={"X-API-Key": API_KEY}).status_code == 200


def test_websocket_route_is_gone(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws?device_id={A}&platform=android") as ws:
            ws.receive_json()
