"""Engine entrypoint: `uv run python -m app.main` (binds 127.0.0.1 only; port 41923 when free, `--port 0` for any).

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

# The engine's usual address is 127.0.0.1:41923, so a browser extension paired by hand (engine address + code)
# still finds it after a restart. Taken by something else: any free port (the native host follows it anyway).
USUAL_PORT = 41923


def _bind(listen: str, port: str, worker: bool = False) -> socket.socket:
    """A listening socket on `port` ("auto": the usual port if free, else any)."""
    auto = port == "auto"
    want = 0 if auto and worker else USUAL_PORT if auto else int(port)

    def listening(p: int) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if os.name == "nt":  # there SO_REUSEADDR would let a second engine share the port
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined,unused-ignore]
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((listen, p))
            sock.listen(2048)  # claims the port now (two engines starting at once can't both get it)
        except OSError:
            sock.close()
            raise
        return sock

    try:
        return listening(want)
    except OSError:
        if not auto or want == 0:
            raise
        return listening(0)


def main(argv: list[str] | None = None) -> None:
    """Start the engine server (writes the discovery file, runs uvicorn)."""
    parser = argparse.ArgumentParser(prog="engine")
    parser.add_argument("--port", default="auto",
                        help=f"auto (default) = {USUAL_PORT} when free, else any free port; 0 = any free port")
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
    sock = _bind(listen, args.port, args.worker)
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
