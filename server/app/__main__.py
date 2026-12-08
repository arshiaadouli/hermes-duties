"""Start the server on the local network: `python -m app`, from the server folder.

HOST and PORT come from .env (defaults: 0.0.0.0, every network the computer is
on, and port 8002). Prints the address phones on the same LAN should use.
"""

import socket

import uvicorn

from .config import Settings

EVERY_INTERFACE = {"0.0.0.0", "::", ""}


def lan_ip() -> str | None:
    """This computer's address on its LAN: the one on the interface its internet
    traffic leaves from. A UDP connect only picks the route; nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            return None


def server_urls(host: str, port: int) -> list[str]:
    if host not in EVERY_INTERFACE:
        return [f"http://{host}:{port}"]
    urls = [f"http://localhost:{port}"]
    if ip := lan_ip():
        urls.append(f"http://{ip}:{port}")
    return urls


def main() -> None:
    settings = Settings()
    for url in server_urls(settings.host, settings.port):
        print(f"Server: {url}")
    uvicorn.run("app.main:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
