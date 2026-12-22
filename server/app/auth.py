"""Login. The users collection decides who gets in: a login code is emailed to the address
it holds for a user (main.py). Clerk only keeps the session the app gets afterwards."""

import secrets
from typing import Any

import httpx2

CLERK_API = "https://api.clerk.com/v1"


async def clerk_ticket(http: httpx2.AsyncClient, secret_key: str, user: dict[str, Any]) -> str:
    """A one-use Clerk sign-in token for a user whose emailed code was just checked.
    Their Clerk user is found by external_id (the users record's _id) and made on first login."""
    headers = {"Authorization": f"Bearer {secret_key}"}
    external_id = str(user["_id"])

    r = await http.get(f"{CLERK_API}/users", params={"external_id": external_id}, headers=headers)
    r.raise_for_status()
    found = r.json()
    if found:
        clerk_id = found[0]["id"]
    else:
        r = await http.post(
            f"{CLERK_API}/users",
            headers=headers,
            json={
                "external_id": external_id,
                "username": user["username"],
                "first_name": user.get("firstName"),
                "last_name": user.get("lastName"),
                # Nobody knows this password, so the only way in is through our own check.
                "password": secrets.token_urlsafe(32),
            },
        )
        r.raise_for_status()
        clerk_id = r.json()["id"]

    r = await http.post(
        f"{CLERK_API}/sign_in_tokens",
        headers=headers,
        json={"user_id": clerk_id, "expires_in_seconds": 60},
    )
    r.raise_for_status()
    return r.json()["token"]


async def rename_clerk_user(http: httpx2.AsyncClient, secret_key: str, user_id: str, username: str) -> None:
    """Give the Clerk account made at this user's first login their new username, if there is one.
    Left with the old one it would keep that name, and a new user who took it could never log in."""
    headers = {"Authorization": f"Bearer {secret_key}"}
    r = await http.get(f"{CLERK_API}/users", params={"external_id": user_id}, headers=headers)
    r.raise_for_status()
    for found in r.json():
        r = await http.patch(f"{CLERK_API}/users/{found['id']}", headers=headers, json={"username": username})
        r.raise_for_status()


async def delete_clerk_user(http: httpx2.AsyncClient, secret_key: str, user: dict[str, Any]) -> None:
    """Remove the Clerk account made for this user at their first login, if there is one.
    Left behind it would keep the username, and a new user with that name could never log in."""
    headers = {"Authorization": f"Bearer {secret_key}"}
    r = await http.get(f"{CLERK_API}/users", params={"external_id": str(user["_id"])}, headers=headers)
    r.raise_for_status()
    for found in r.json():
        r = await http.delete(f"{CLERK_API}/users/{found['id']}", headers=headers)
        r.raise_for_status()
