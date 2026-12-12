"""Engine entrypoint: `uv run python -m app.main --port 0` (binds 127.0.0.1 only)."""

from __future__ import annotations

import argparse
import json
import socket

import uvicorn

from app.api.app import create_app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="engine")
    parser.add_argument("--port", type=int, default=0, help="0 = ephemeral port")
    args = parser.parse_args(argv)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", args.port))
    port = sock.getsockname()[1]
    print(json.dumps({"host": "127.0.0.1", "port": port}), flush=True)

    server = uvicorn.Server(uvicorn.Config(create_app(), log_level="info"))
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
