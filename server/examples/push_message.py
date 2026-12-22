"""Example: push a message to the MessageListener app from your own Python code.

push_message() is all you need. Copy it, with PushError, into any program
that should notify the phones: a backend, a cron job, a monitoring script. It
uses only the standard library.

What happens when you call it:
  1. The server saves the message in MongoDB.
  2. It pushes a notification: FCM for Android phones, APNs for iPhones.
  3. It answers with the saved message plus `delivered`, the number of phones
     that FCM or APNs accepted the push for.
Phones that don't get the banner (switched off, notifications disabled) still
see the message in the app's list the next time it opens.

Try it from the server folder, with the server running (python -m app):
  python examples/push_message.py
It sends one message to every phone, then one to a single phone if any is
registered.
"""

import json
import urllib.error
import urllib.request


class PushError(Exception):
    """The server refused the message, or couldn't be reached."""


def push_message(
    title: str,
    body: str = "",
    device_id: str | None = None,
    *,
    notification_id: str | None = None,
    server_url: str = "http://localhost:8002",
    api_key: str | None = None,
    timeout: float = 15,
) -> dict:
    """Send a message and push it to the phones.

    title       1–200 characters; the banner's bold first line.
    body        up to 4000 characters. A banner shows about the first 1,000
                bytes; the app's list shows it all.
    device_id   send to one phone only: the Device ID the app shows on screen.
                Leave it out to send to every phone.
    notification_id   the id of the notification the message is about (GET /notifications
                lists them). The push then goes only to the phones of its users (notification_users).
                Leave it out for a message about none.
    api_key     needed only if the server's .env sets API_KEY.

    Returns the server's answer, for example:
      {"id": "675...", "title": "...", "body": "...", "device_id": null,
       "created_at": "2026-12-07T06:30:00.123000Z", "delivered": 2}
    """
    payload = {"title": title, "body": body}
    if device_id:
        payload["device_id"] = device_id
    if notification_id:
        payload["notification_id"] = notification_id
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key

    request = urllib.request.Request(
        f"{server_url.rstrip('/')}/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        # 401: missing or wrong API key. 422: invalid input; the body says which field.
        detail = e.read().decode("utf-8", errors="replace")
        raise PushError(f"Server refused the message (HTTP {e.code}): {detail}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        # A timeout can happen after the server saved the message, so it may still arrive.
        raise PushError(f"Could not reach {server_url}: {getattr(e, 'reason', e)}") from e


def list_devices(*, server_url: str = "http://localhost:8002", api_key: str | None = None) -> list[dict]:
    """The registered phones, most recently seen first. `can_push` says whether
    the server has a push token for it; `group` is the phone's group record, or None."""
    headers = {"X-API-Key": api_key} if api_key else {}
    request = urllib.request.Request(f"{server_url.rstrip('/')}/devices", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        raise PushError(f"GET /devices failed (HTTP {e.code}): {e.read().decode(errors='replace')}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise PushError(f"Could not reach {server_url}: {getattr(e, 'reason', e)}") from e


def main() -> None:
    # Read SERVER_URL and API_KEY the way send.py does: server/.env, then the environment.
    import os
    import sys
    from pathlib import Path

    from dotenv import dotenv_values

    config = {**dotenv_values(Path(__file__).resolve().parent.parent / ".env"), **os.environ}
    server_url = config.get("SERVER_URL") or "http://localhost:8002"
    api_key = config.get("API_KEY") or None

    try:
        # 1. Every phone.
        sent = push_message(
            "Hello everyone",
            "This message goes to every phone.",
            server_url=server_url,
            api_key=api_key,
        )
        print(f"Sent {sent['id']} to every phone: pushed to {sent['delivered']} device(s)")

        # 2. One phone: here, the most recently seen one that can receive pushes.
        phone = next((d for d in list_devices(server_url=server_url, api_key=api_key) if d["can_push"]), None)
        if phone is None:
            print("No phone with a push token yet: open the installed app and allow notifications.")
            return
        sent = push_message(
            "Just for you",
            f"Only the {phone['platform']} phone {phone['id']} gets this one.",
            device_id=phone["id"],
            server_url=server_url,
            api_key=api_key,
        )
        print(f"Sent {sent['id']} to {phone['id']}: pushed to {sent['delivered']} device(s)")
    except PushError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
