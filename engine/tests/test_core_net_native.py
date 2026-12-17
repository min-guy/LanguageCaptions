import io
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from app import native_host as nh
from app.net import NetGateway, OfflineError, install_socket_guard


@pytest.fixture
def loopback() -> None:
    """Inside the offline harness (`unshare -rn`) `lo` starts down; bring it up (no external route)."""
    import shutil
    import subprocess

    ip = shutil.which("ip")
    if ip:
        subprocess.run([ip, "link", "set", "lo", "up"], check=False, capture_output=True)


def test_gateway_refuses_when_offline() -> None:
    gw = NetGateway(offline=True)
    with pytest.raises(OfflineError):
        gw.get("http://example.invalid/")
    with pytest.raises(OfflineError):
        gw.client().get("http://example.invalid/")
    seen: list[bool] = []
    gw.add_listener(seen.append)
    assert gw.set_offline(False) and not gw.set_offline(False) and seen == [False]


def test_socket_guard_blocks_external_allows_loopback(loopback: None) -> None:
    from app import net

    gw = NetGateway(offline=True)
    install_socket_guard(gw)
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.socket()
    c.connect(srv.getsockname())  # loopback is fine
    c.close()
    srv.close()
    net.gateway.set_offline(True)
    s = socket.socket()
    try:
        with pytest.raises(OfflineError):
            s.connect(("203.0.113.1", 80))
    finally:
        s.close()
        net.gateway.set_offline(False)


def test_framing_roundtrip() -> None:
    buf = io.BytesIO()
    nh.write_message(buf, {"type": "ping", "id": 3})
    buf.seek(0)
    assert nh.read_message(buf) == {"type": "ping", "id": 3}
    assert nh.read_message(buf) is None


def test_host_ping_discover_and_errors(tmp_path: Path) -> None:
    assert nh.handle({"type": "ping"}) == {"ok": True, "type": "pong"}
    assert nh.handle({"type": "discover"}, tmp_path)["error"] == "engine_not_running"
    assert nh.handle({"type": "zzz"}, tmp_path)["error"] == "unknown_request"
    from app.store import paths

    paths.write_discovery(4321, directory=tmp_path, data_directory=tmp_path)
    out = nh.handle({"type": "discover"}, tmp_path)
    assert out["ok"] and out["port"] == 4321 and "token" not in out


def test_host_pairs_against_engine(tmp_path: Path, loopback: None) -> None:
    from app.store import paths

    seen: dict[str, Any] = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            data = json.dumps({"token": "tok", "contractVersion": 1, "engineVersion": "0"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a: Any) -> None:
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (tmp_path / "pairing_code").write_text("123456\n")
    paths.write_discovery(srv.server_port, directory=tmp_path, data_directory=tmp_path)
    out = nh.handle({"type": "pair", "clientName": "ext"}, tmp_path)
    srv.shutdown()
    assert out["ok"] and out["token"] == "tok" and out["port"] == srv.server_port
    assert seen["body"]["code"] == "123456"


def test_run_loop(tmp_path: Path) -> None:
    i, o = io.BytesIO(), io.BytesIO()
    nh.write_message(i, {"type": "ping", "id": 1})
    i.seek(0)
    nh.run(i, o, tmp_path)
    o.seek(0)
    assert nh.read_message(o) == {"ok": True, "type": "pong", "id": 1}


def test_install_manifests(tmp_path: Path) -> None:
    files = nh.install(["b" * 32], home=tmp_path)
    assert len(files) == 2
    names = {f.relative_to(tmp_path).as_posix() for f in files}
    assert ".config/BraveSoftware/Brave-Browser/NativeMessagingHosts/com.lla.engine.json" in names
    assert ".config/chromium/NativeMessagingHosts/com.lla.engine.json" in names
    m = json.loads(files[0].read_text(encoding="utf-8"))
    assert m["name"] == "com.lla.engine" and m["type"] == "stdio"
    assert m["allowed_origins"] == [f"chrome-extension://{x}/" for x in (nh.EXTENSION_ID, "b" * 32)]  # its own id always
    assert Path(m["path"]).is_absolute() and Path(m["path"]).exists()
    assert len(nh.uninstall(home=tmp_path)) == 2


def test_install_writes_its_own_launcher_and_reports_status(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    files = nh.install(["c" * 32], ("brave",), home=tmp_path, launcher_dir=tmp_path / "nh")
    launcher = Path(json.loads(files[0].read_text(encoding="utf-8"))["path"])
    assert launcher == tmp_path / "nh" / "lla-native-host.sh"
    if os.name != "nt":
        assert os.access(launcher, os.X_OK)
        text = launcher.read_text(encoding="utf-8")
        assert sys.executable in text and "-m app.native_host run" in text
        # The launcher really starts the host: one ping over native messaging framing.
        i = io.BytesIO()
        nh.write_message(i, {"type": "ping"})
        r = subprocess.run([str(launcher)], input=i.getvalue(), capture_output=True, timeout=60, check=False,
                            env={"PATH": "/usr/bin:/bin"})
        assert nh.read_message(io.BytesIO(r.stdout)) == {"ok": True, "type": "pong"}
    st = nh.status(home=tmp_path)
    assert [(s["browser"], s["extensionIds"], s["launcherExists"]) for s in st] == [("brave", [nh.EXTENSION_ID, "c" * 32], True)]


def test_install_rejects_bad_extension_ids(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        nh.install(["not-an-id"], home=tmp_path, launcher_dir=tmp_path / "nh")
    assert nh.check_ext_ids([" " + "P" * 32 + " "]) == ["p" * 32]


def test_detected_browsers(tmp_path: Path) -> None:
    assert nh.detected_browsers(tmp_path) == nh.DEFAULT_BROWSERS  # nothing installed: defaults
    (tmp_path / ".config" / "google-chrome").mkdir(parents=True)
    assert nh.detected_browsers(tmp_path) == ("chrome",)


def test_running_profiles_and_custom_profile_install(tmp_path: Path) -> None:
    import os

    proc = tmp_path / "proc"
    def fake(pid: str, exe: str, cmdline: bytes) -> None:
        d = proc / pid
        d.mkdir(parents=True)
        (d / "cmdline").write_bytes(cmdline)
        os.symlink(exe, d / "exe")
    prof = tmp_path / "my profile"
    # Chromium rewrites argv into one space-joined string; its child processes carry --type=.
    fake("10", "/opt/brave-bin/brave", f"/opt/brave-bin/brave --remote-debugging-port=9222 --user-data-dir={prof}\0".encode())
    fake("11", "/opt/brave-bin/brave", f"/opt/brave-bin/brave --type=renderer --user-data-dir={tmp_path / 'child'}".encode())
    fake("12", "/usr/bin/chromium", b"/usr/bin/chromium\0--user-data-dir\0/tmp/other\0")
    fake("13", "/usr/bin/python3", b"python3\0--user-data-dir=/tmp/not-a-browser\0")
    (proc / "self").mkdir()
    found = {str(d): b for b, d in nh.running_profiles(proc)}
    assert found == {str(prof.resolve()): "brave", str(Path("/tmp/other").resolve()): "chromium"}

    store = tmp_path / "nh"
    files = nh.install(["d" * 32], ("brave",), home=tmp_path, launcher_dir=store, profiles=[("brave", prof)])
    assert prof / "NativeMessagingHosts" / "com.lla.engine.json" in files
    # Listed while that browser is closed too (remembered), with its profile folder.
    st = [s for s in nh.status(home=tmp_path, profiles=[], store_dir=store) if s.get("profile")]
    assert [(s["browser"], s["profile"], s["extensionIds"]) for s in st] == [("brave", str(prof), [nh.EXTENSION_ID, "d" * 32])]


def test_install_allows_the_extension_without_an_id(tmp_path: Path) -> None:
    """The extension's id is fixed by its manifest key, so nobody has to paste it."""
    files = nh.install(None, ("brave",), home=tmp_path, launcher_dir=tmp_path / "nh")
    assert json.loads(files[0].read_text())["allowed_origins"] == [f"chrome-extension://{nh.EXTENSION_ID}/"]
