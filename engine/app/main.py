"""Engine entrypoint: `uv run python -m app.main --port 0` (binds 127.0.0.1 only).

Prints one JSON line `{"host","port","pid"}` on stdout, the pairing code on stderr, and writes
`$XDG_RUNTIME_DIR/lla/engine.json` (discovery file for the native host / Electron).
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import socket
import sys
from pathlib import Path

import uvicorn

from app.api.app import create_app
from app.api.common import ENGINE_VERSION, EngineConfig
from app.contracts import CONTRACT_VERSION
from app.net import install_socket_guard
from app.store import paths


def main(argv: list[str] | None = None) -> None:
    """Start the engine server (writes the discovery file, runs uvicorn)."""
    parser = argparse.ArgumentParser(prog="engine")
    parser.add_argument("--port", type=int, default=0, help="0 = ephemeral port")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--runtime-dir", type=Path, default=None)
    parser.add_argument("--worker", action="store_true",
                        help="8B: serve speech recognition, translation and the LLM to another computer's engine on "
                             "the LAN (pair it with the code printed below); nothing else is served")
    parser.add_argument("--listen", default=None, help="address to listen on (default 127.0.0.1; 0.0.0.0 with --worker)")
    args = parser.parse_args(argv)
    listen = args.listen or ("0.0.0.0" if args.worker else "127.0.0.1")

    if args.data_dir is None:
        paths.migrate_legacy_data_dir()
    config = EngineConfig.from_env(args.data_dir)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((listen, args.port))
    port = sock.getsockname()[1]
    config.port = port
    config.worker_mode = args.worker

    install_socket_guard()
    app = create_app(config)
    ctx = app.state.engine

    runtime = args.runtime_dir
    if not args.worker:  # a worker is not this computer's engine: the app and extension must not find it
        paths.write_discovery(
            port,
            engine_version=ENGINE_VERSION,
            contract_version=CONTRACT_VERSION,
            data_directory=config.data_dir,
            directory=runtime,
        )
        atexit.register(paths.remove_discovery, runtime)
    print(json.dumps({"host": listen, "port": port, "pid": os.getpid(), **({"worker": True} if args.worker else {})}),
          flush=True)
    print(
        f"Pairing code: {ctx.auth.code}  (also in {ctx.auth.code_path})",
        file=sys.stderr,
        flush=True,
    )

    server = uvicorn.Server(uvicorn.Config(app, log_level="info"))
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
