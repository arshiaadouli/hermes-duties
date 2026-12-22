import pytest
from bson import ObjectId

from .conftest import API_KEY

NO_SUCH_ID = "0" * 24
TANK = {"name": "Tank Gauge", "slug": "tank-gauge"}
GATE = {"name": "ANPR Gate", "slug": "anpr-gate"}


def test_create_then_update_an_application(client, raw_db):
    r = client.post("/applications", json=TANK)
    assert r.status_code == 201
    application_id = r.json()["id"]
    assert r.json() == {"id": application_id, **TANK}
    assert raw_db.applications.find_one() == {"_id": ObjectId(application_id), **TANK}  # a name and a slug, no more

    r = client.put(f"/applications/{application_id}", json={"name": "Tank Gauges"})
    assert r.status_code == 200
    assert r.json() == {"id": application_id, "name": "Tank Gauges", "slug": "tank-gauge"}  # slug left out, so kept
    r = client.put(f"/applications/{application_id}", json={"slug": "tanks"})
    assert r.json() == {"id": application_id, "name": "Tank Gauges", "slug": "tanks"}  # and so is a name left out
    assert client.get("/applications").json() == [r.json()]


def test_list_has_every_application_by_name(client, raw_db):
    assert client.get("/applications").json() == []
    tank = client.post("/applications", json=TANK).json()
    # Put in by hand with a field of its own: the list has every field of a record.
    gate_id = raw_db.applications.insert_one(GATE | {"icon": "camera"}).inserted_id
    r = client.get("/applications")
    assert r.status_code == 200
    assert r.json() == [{"id": str(gate_id), **GATE, "icon": "camera"}, tank]
    assert all(isinstance(a["id"], str) and "_id" not in a for a in r.json())


def test_one_application_is_read_by_id_as_the_list_has_it(client, raw_db):
    tank_id = client.post("/applications", json=TANK).json()["id"]
    # Put in by hand with a field of its own: one application has every field of its record too.
    gate_id = str(raw_db.applications.insert_one(GATE | {"icon": "camera"}).inserted_id)
    tank, gate = {"id": tank_id, **TANK}, {"id": gate_id, **GATE, "icon": "camera"}
    for application in (tank, gate):
        r = client.get(f"/applications/{application['id']}")
        assert (r.status_code, r.json()) == (200, application)
    assert client.get("/applications").json() == [gate, tank]

    r = client.get(f"/applications/{NO_SUCH_ID}")
    assert (r.status_code, r.json()) == (404, {"detail": f"No application with id {NO_SUCH_ID}"})
    assert client.get("/applications/not-an-id").status_code == 422


def test_application_refusals(client, raw_db):
    assert client.post("/applications", json={"name": "Tank Gauge"}).status_code == 422  # no slug
    assert client.post("/applications", json={"name": "Tank Gauge", "slug": "tank gauge"}).status_code == 422
    assert raw_db.applications.count_documents({}) == 0

    application_id = client.post("/applications", json=TANK).json()["id"]
    assert client.put(f"/applications/{application_id}", json={}).status_code == 422  # nothing to change
    # The good name of a refused body is not stored either.
    assert client.put(f"/applications/{application_id}", json={"name": "x", "slug": "tank gauge"}).status_code == 422
    assert client.put(f"/applications/{NO_SUCH_ID}", json={"name": "x"}).status_code == 404
    assert client.put("/applications/not-an-id", json={"name": "x"}).status_code == 422
    # Nothing was changed, and an update never makes an application.
    assert list(raw_db.applications.find()) == [{"_id": ObjectId(application_id), **TANK}]


def test_applications_need_the_api_key(secured_client):
    assert secured_client.get("/applications").status_code == 401  # the list too, unlike GET /notifications
    assert secured_client.post("/applications", json=TANK).status_code == 401
    assert secured_client.put(f"/applications/{NO_SUCH_ID}", json={"name": "x"}).status_code == 401
    assert secured_client.delete(f"/applications/{NO_SUCH_ID}").status_code == 401

    key = {"X-API-Key": API_KEY}
    r = secured_client.post("/applications", json=TANK, headers=key)
    assert r.status_code == 201
    assert secured_client.get(f"/applications/{r.json()['id']}").status_code == 401  # it is there, the key is not
    assert secured_client.get("/applications", headers=key).status_code == 200
    assert secured_client.get(f"/applications/{r.json()['id']}", headers=key).status_code == 200
    assert secured_client.put(f"/applications/{r.json()['id']}", json={"name": "x"}, headers=key).status_code == 200
    assert secured_client.delete(f"/applications/{r.json()['id']}", headers=key).status_code == 204


def test_delete_removes_an_unused_application(client, raw_db):
    application_id = client.post("/applications", json=TANK).json()["id"]
    r = client.delete(f"/applications/{application_id}")
    assert (r.status_code, r.content) == (204, b"")
    assert raw_db.applications.count_documents({}) == 0
    assert client.delete(f"/applications/{application_id}").status_code == 404  # already gone
    assert client.delete("/applications/not-an-id").status_code == 422


# A notification keeps its application's id as text; one put in by hand may have it as an ObjectId.
@pytest.mark.parametrize("kept_as", [str, ObjectId])
def test_delete_refuses_an_application_that_still_has_a_notification(client, raw_db, kept_as):
    old = client.post("/applications", json=TANK).json()["id"]
    new = client.post("/applications", json=GATE).json()["id"]
    notification = {"name": "Low level", "slug": "low-level", "applicationId": kept_as(old)}
    notification_id = raw_db.notifications.insert_one(notification).inserted_id

    r = client.delete(f"/applications/{old}")
    assert r.status_code == 409 and "1 notification" in r.json()["detail"]
    assert raw_db.applications.count_documents({}) == 2  # nothing was deleted
    assert raw_db.notifications.count_documents({}) == 1

    # Move the notification to the other application, then the old one goes and the new one is the one refused.
    assert client.put(f"/notifications/{notification_id}", json={"application_id": new}).status_code == 200
    assert client.delete(f"/applications/{old}").status_code == 204
    assert client.delete(f"/applications/{new}").status_code == 409
    assert client.delete(f"/notifications/{notification_id}").status_code == 204  # delete it, then that one goes too
    assert client.delete(f"/applications/{new}").status_code == 204
    assert raw_db.applications.count_documents({}) == 0
