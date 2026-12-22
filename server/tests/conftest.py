from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient

from app.config import Settings
from app.main import create_app
from app.push import PushNotice, PushResult, Pusher, PushTarget

API_KEY = "test-secret"


def register(client, device_id, platform="android", **fields):
    """PUT /devices/{id}. Leaving out push_token leaves the key out of the body."""
    return client.put(f"/devices/{device_id}", json={"platform": platform, **fields})


class FakeSender:
    """Stands in for FCM or APNs: records every send and answers ACCEPTED,
    or whatever results_by_token says for a token."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.calls: list[tuple[PushNotice, list[PushTarget]]] = []
        self.results_by_token: dict[str, PushResult] = {}
        self.during_send: Callable[[], object] | None = None

    async def send(self, notice, targets):
        self.calls.append((notice, list(targets)))
        if self.during_send is not None:
            self.during_send()
        return [self.results_by_token.get(t.token, PushResult.ACCEPTED) for t in targets]

    async def aclose(self) -> None:
        pass


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Same server as .env, but a throwaway database, no API key and no push credentials."""
    base = Settings()
    return base.model_copy(
        update={
            "db_name": f"{base.db_name}_test",
            "api_key": None,
            # Never the real key: the login tests answer for Clerk themselves.
            "clerk_secret_key": "sk_test_fake",
            # Tests never send real mail.
            "smtp_password": None,
            # Whatever push setup .env has, tests start from none.
            "firebase_credentials": None,
            "apns_key_file": None,
            "apns_key_id": None,
            "apns_team_id": None,
            "apns_bundle_id": None,
            # The same for pictures; picture_client turns them on.
            "public_base_url": None,
            "media_secret": None,
        }
    )


@pytest.fixture(scope="session")
def raw_db(test_settings):
    # Guard: tests drop this database, so never let it be the real one.
    assert test_settings.db_name.endswith("_test"), test_settings.db_name
    client = MongoClient(test_settings.db_uri)
    client.drop_database(test_settings.db_name)
    yield client[test_settings.db_name]
    client.drop_database(test_settings.db_name)
    client.close()


@pytest.fixture(scope="session")
def fcm() -> FakeSender:
    return FakeSender()


@pytest.fixture(scope="session")
def apns() -> FakeSender:
    return FakeSender()


@pytest.fixture(autouse=True)
def clean(raw_db, fcm, apns):
    for name in raw_db.list_collection_names():
        raw_db[name].delete_many({})
    fcm.reset()
    apns.reset()


@pytest.fixture(scope="session")
def client(test_settings, raw_db, fcm, apns):
    # Emptied first: this starts before `clean` runs, and the server refuses to start on a record
    # in the shape from before notifications, which the test that ran just before may have left.
    for name in raw_db.list_collection_names():
        raw_db[name].delete_many({})
    with TestClient(create_app(test_settings, pusher=Pusher(fcm=fcm, apns=apns))) as c:
        yield c


@pytest.fixture
def secured_client(test_settings, raw_db, fcm, apns):
    settings = test_settings.model_copy(update={"api_key": API_KEY})
    with TestClient(create_app(settings, pusher=Pusher(fcm=fcm, apns=apns))) as c:
        yield c


@pytest.fixture
def unconfigured_client(test_settings, raw_db):
    """A server with neither FCM nor APNs set up."""
    with TestClient(create_app(test_settings, pusher=Pusher())) as c:
        yield c


@pytest.fixture
def anpr_root(tmp_path):
    """A stand-in for /mnt/anpr/entry."""
    root = tmp_path / "entry"
    root.mkdir()
    return root


@pytest.fixture
def picture_client(test_settings, raw_db, fcm, apns, anpr_root, tmp_path):
    """A server set up to serve pictures from a fake ANPR folder."""
    settings = test_settings.model_copy(
        update={
            "anpr_entry_root": anpr_root,
            "media_dir": tmp_path / "media",
            "public_base_url": "http://phone.test:8002",
            "media_secret": "media-secret",
            "anpr_wait_seconds": 0.3,
        }
    )
    with TestClient(create_app(settings, pusher=Pusher(fcm=fcm, apns=apns))) as c:
        yield c
