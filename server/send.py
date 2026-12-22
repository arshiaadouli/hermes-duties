"""Send a message to the app through the FastAPI server.

Usage:
  python send.py "Title" "Message body"              -> every device
  python send.py "Title" "Message body" <device-id>  -> one device (the app shows its id)
  python send.py "Title" "Message body" --image /mnt/anpr/entry/<date>/<time>/<plate>.jpg
                                                     -> with the event's pictures (any --image works with the forms above)
  python send.py "Title" "Message body" --actions    -> the banner has Accept and Decline buttons (works with the forms above)
  python send.py "Title" "Message body" --notification <notification-id>
                                                     -> says which notification the message is about: only the phones of
                                                        its users (notification_users) get the push; with --actions the
                                                        buttons are that notification's (works with the forms above)

Reads SERVER_URL (default http://localhost:8002) and API_KEY from .env or the
environment. The server saves the message, then pushes it as a notification
(FCM for Android, APNs for iPhone). The app's list shows it too: a message about a
notification only to that notification's users (notification_users).
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import dotenv_values


def main(argv: list[str]) -> int:
    values = {}
    for option in ("--image", "--notification"):  # the two options that take a value
        if option in argv:
            i = argv.index(option)
            if i + 1 >= len(argv):
                print(__doc__)
                return 2
            values[option] = argv[i + 1]
            argv = argv[:i] + argv[i + 2 :]
    actionable = "--actions" in argv
    argv = [arg for arg in argv if arg != "--actions"]
    if not 1 <= len(argv) <= 3:
        print(__doc__)
        return 2
    title, body, device_id = (argv + ["", ""])[:3]

    config = {**dotenv_values(Path(__file__).with_name(".env")), **os.environ}
    server = (config.get("SERVER_URL") or "http://localhost:8002").rstrip("/")

    payload = {"title": title, "body": body}
    if device_id:
        payload["device_id"] = device_id
    if "--image" in values:
        payload["image_path"] = values["--image"]
    if "--notification" in values:
        payload["notification_id"] = values["--notification"]
    if actionable:
        payload["actionable"] = True
    headers = {"Content-Type": "application/json"}
    if config.get("API_KEY"):
        headers["X-API-Key"] = config["API_KEY"]

    request = urllib.request.Request(
        f"{server}/messages", data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            sent = json.load(response)
    except urllib.error.HTTPError as e:
        print(f"Error {e.code}: {e.read().decode(errors='replace')}", file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print(f"Could not reach {server}: {e.reason}", file=sys.stderr)
        return 1

    print(f"Sent: {sent['id']} (pushed to {sent['delivered']} device(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
