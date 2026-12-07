"""Start the game server: ``python -m mmgame [--tunnel] [--port 8000]``.

Without ``--tunnel`` the game is reachable on this computer and, on a home
network, from phones on the same Wi-Fi. Networks like eduroam block phones
from reaching a laptop directly, so for those use ``--tunnel``: it starts a
free Cloudflare quick tunnel (needs ``cloudflared``, install it with
``brew install cloudflared``) and prints a public https link that works from
any phone. The QR code on the big screen then points to that link.
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import socket
import subprocess
import sys
import threading

import uvicorn

from mmgame.server import GameServer, create_app

TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def lan_ip() -> str | None:
    """This computer's address on the local network (no packets are sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return None


def banner(lines: list[str]) -> None:
    width = max(len(line) for line in lines) + 4
    print("\n" + "=" * width)
    for line in lines:
        print(f"  {line}")
    print("=" * width + "\n", flush=True)


def start_tunnel(port: int, server: GameServer) -> subprocess.Popen:
    """Start cloudflared and set the server's public URL once the tunnel is up."""
    if shutil.which("cloudflared") is None:
        sys.exit("cloudflared isn't installed. Install it with:  brew install cloudflared")
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://localhost:{port}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )

    def watch() -> None:
        for line in proc.stderr:
            match = TUNNEL_URL.search(line)
            if match and server.public_url is None:
                server.public_url = match.group(0)
                banner([
                    "Tunnel is up. Open the game at:",
                    "",
                    f"    {server.public_url}",
                    "",
                    "Phones can join from any network, including eduroam.",
                    "(The link can take ~30 seconds to start working.)",
                ])

    threading.Thread(target=watch, daemon=True).start()
    return proc


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the market making game server.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--tunnel", action="store_true", help="make the game reachable from anywhere via Cloudflare")
    parser.add_argument("--public-url", help="the address phones should use, if you set up hosting yourself")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = GameServer(public_url=args.public_url)
    app = create_app(server)

    tunnel = None
    if args.tunnel:
        tunnel = start_tunnel(args.port, server)
    else:
        ip = lan_ip()
        if ip and server.public_url is None:
            server.public_url = f"http://{ip}:{args.port}"  # so the QR code isn't "localhost"
        banner([
            f"Game running at http://localhost:{args.port}",
            *([f"Phones on the same Wi-Fi: http://{ip}:{args.port}"] if ip else []),
            "On eduroam or other shared networks, restart with --tunnel.",
        ])
    try:
        uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")
    finally:
        if tunnel:
            tunnel.terminate()


if __name__ == "__main__":
    main()
