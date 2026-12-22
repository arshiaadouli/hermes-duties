"""send.py, the command-line sender: what its options put in the request."""

import io
import json

import send


def test_the_options_go_into_the_message_that_is_posted(monkeypatch):
    posted = []

    class Answer:
        def __enter__(self):
            return io.BytesIO(json.dumps({"id": "675", "delivered": 0}).encode())

        def __exit__(self, *error):
            return False

    def fake_urlopen(request, timeout):
        posted.append(json.loads(request.data))
        return Answer()

    monkeypatch.setattr(send.urllib.request, "urlopen", fake_urlopen)  # nothing leaves the test
    options = ["--notification", "a" * 24, "--actions", "--image", "/mnt/anpr/entry/1RS3CO.jpg"]
    assert send.main(["Car", "at the gate", "device-aaaa-0001", *options]) == 0
    assert send.main(["Car"]) == 0
    assert posted == [
        {
            "title": "Car", "body": "at the gate", "device_id": "device-aaaa-0001",
            "image_path": "/mnt/anpr/entry/1RS3CO.jpg", "notification_id": "a" * 24, "actionable": True,
        },
        {"title": "Car", "body": ""},
    ]
    for no_value in ("--notification", "--image"):  # an option that takes a value, given without one
        assert send.main(["Car", no_value]) == 2
    assert len(posted) == 2
