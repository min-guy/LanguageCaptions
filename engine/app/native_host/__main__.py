"""`python -m app.native_host run|install|uninstall`."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from app.native_host import (
    BROWSER_DIRS,
    DEFAULT_BROWSERS,
    EXTENSION_ID,
    WINDOWS_REG_KEYS,
    detected_browsers,
    install,
    run,
    running_profiles,
    status,
    uninstall,
)


def main(argv: list[str] | None = None) -> None:
    """Run the native messaging host (stdin/stdout loop) or install/uninstall it."""
    p = argparse.ArgumentParser(prog="app.native_host")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="serve native messaging requests on stdin/stdout")
    st = sub.add_parser("status", help="print the installed manifests as JSON")
    st.add_argument("--home", type=Path, default=None, help="home dir (for tests)")
    for name in ("install", "uninstall"):
        sp = sub.add_parser(name)
        sp.add_argument("--browser", action="append", choices=[*WINDOWS_REG_KEYS, "all", "detected"],
                        help=f"default: {', '.join(DEFAULT_BROWSERS)}; detected: those with a config folder, plus "
                             "running browsers started with --user-data-dir")
        sp.add_argument("--home", type=Path, default=None, help="home dir (for tests)")
        if name == "install":
            sp.add_argument("--user-data-dir", action="append", type=Path, default=[],
                            help="also install into this browser profile folder (a browser started with --user-data-dir)")
            sp.add_argument("--ext-id", action="append", default=None,
                            help=f"another extension id to allow besides the extension's own {EXTENSION_ID} "
                                 "(default $LLA_EXTENSION_ID)")
    a = p.parse_args(argv)
    if a.cmd == "run":
        return run()
    if a.cmd == "status":
        print(json.dumps(status(a.home)))
        return None
    every = tuple(WINDOWS_REG_KEYS if os.name == "nt" else BROWSER_DIRS)
    if a.browser and "all" in a.browser:
        browsers = every
    elif a.browser and "detected" in a.browser:
        browsers = every if os.name == "nt" else detected_browsers(a.home)
    else:
        browsers = tuple(a.browser or DEFAULT_BROWSERS)
    if a.cmd == "install":
        profiles = [("custom", d.expanduser().resolve()) for d in a.user_data_dir]
        if a.browser and "detected" in a.browser and a.home is None:
            profiles += running_profiles()
        try:
            files = install(a.ext_id, browsers, a.home, profiles=profiles)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            sys.exit(2)
        for f in files:
            print(f"wrote {f}")
    else:
        for f in uninstall(browsers, a.home):
            print(f"removed {f}")


if __name__ == "__main__":
    main()
