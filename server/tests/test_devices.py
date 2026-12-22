import time
from datetime import datetime

import pytest
from bson import ObjectId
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


def test_listed_device_carries_its_whole_group(client, raw_db):
    group_id = raw_db.groups.insert_one({"name": "anpr", "slug": "anpr"}).inserted_id
    register(client, A)
    register(client, B)
    raw_db.devices.update_one({"_id": A}, {"$set": {"groupId": str(group_id)}})
    assert listed(client)[A]["group"] == {"id": str(group_id), "name": "anpr", "slug": "anpr"}
    assert listed(client)[B]["group"] is None  # no groupId

    raw_db.groups.delete_many({})
    assert listed(client)[A]["group"] is None  # groupId of a group that is gone
    assert "group" not in register(client, A).json()  # the open PUT never shows it


def test_listed_device_carries_a_group_put_in_by_hand_with_ids_as_text_and_its_real_id(client, raw_db):
    tank, gate = "a" * 24, "b" * 24
    # As a record put in by hand may be: one id kept as an ObjectId, and a field named id that is not the record's id.
    by_hand = {"name": "anpr", "slug": "anpr", "notificationIds": [tank, ObjectId(gate)], "id": "typed-in"}
    group_id = str(raw_db.groups.insert_one(by_hand).inserted_id)
    register(client, A)
    raw_db.devices.update_one({"_id": A}, {"$set": {"groupId": group_id}})

    r = client.get("/devices")
    group = {"id": group_id, "name": "anpr", "slug": "anpr", "notificationIds": [tank, gate]}
    assert (r.status_code, r.json()[0]["group"]) == (200, group)


def create(client, device_id, group_id, **fields):
    return client.post("/devices", json={"id": device_id, "platform": "android", "group_id": group_id, **fields})


def test_post_creates_a_device_in_its_group(client, raw_db):
    group_id = str(raw_db.groups.insert_one({"name": "anpr", "slug": "anpr"}).inserted_id)
    r = create(client, A, group_id, push_token="tok-a")
    assert r.status_code == 201
    assert r.json()["group"] == {"id": group_id, "name": "anpr", "slug": "anpr"}
    assert r.json()["can_push"] is True
    assert raw_db.devices.find_one({"_id": A})["groupId"] == group_id

    register(client, A, push_token="tok-a2")  # the app's own registration keeps the group
    assert listed(client)[A]["group"]["id"] == group_id


def test_post_refuses_a_taken_id_and_a_bad_group(client, raw_db):
    group_id = str(raw_db.groups.insert_one({"name": "anpr"}).inserted_id)
    register(client, A, push_token="tok-a")
    assert create(client, A, group_id).status_code == 409
    assert "groupId" not in raw_db.devices.find_one({"_id": A})  # left as it was

    assert create(client, B, "0" * 24).status_code == 422  # no such group
    assert client.post("/devices", json={"id": B, "platform": "android"}).status_code == 422  # no group_id
    assert raw_db.devices.find_one({"_id": B}) is None


def set_group(client, device_id, group_id):
    return client.put(f"/devices/{device_id}/group", json={"group_id": group_id})


def test_put_group_moves_an_existing_device_and_nothing_else(client, raw_db):
    old = str(raw_db.groups.insert_one({"name": "anpr"}).inserted_id)
    new = str(raw_db.groups.insert_one({"name": "gate"}).inserted_id)
    before = register(client, A, push_token="tok-a").json()

    assert set_group(client, A, old).json()["group"] == {"id": old, "name": "anpr"}
    r = set_group(client, A, new)
    assert r.status_code == 200
    assert r.json() == {**before, "group": {"id": new, "name": "gate"}}  # token and times untouched
    assert listed(client)[A]["group"]["id"] == new


def test_put_group_refuses_an_unknown_group_or_device(client, raw_db):
    group_id = str(raw_db.groups.insert_one({"name": "anpr"}).inserted_id)
    register(client, A)
    set_group(client, A, group_id)
    assert set_group(client, A, "0" * 24).status_code == 422  # no such group
    assert client.put(f"/devices/{A}/group", json={}).status_code == 422  # no group_id
    assert raw_db.devices.find_one({"_id": A})["groupId"] == group_id  # left as it was

    assert set_group(client, B, group_id).status_code == 404
    assert raw_db.devices.find_one({"_id": B}) is None  # never creates a device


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
    assert create(secured_client, B, "any").status_code == 401
    assert set_group(secured_client, A, "any").status_code == 401


def test_websocket_route_is_gone(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws?device_id={A}&platform=android") as ws:
            ws.receive_json()
