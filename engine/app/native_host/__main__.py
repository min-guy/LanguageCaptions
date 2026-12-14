"""`python -m app.native_host run|install|uninstall`."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from app.native_host import (
    BROWSER_DIRS,
    DEFAULT_BROWSERS,
    PLACEHOLDER_EXT_ID,
    WINDOWS_REG_KEYS,
    install,
    run,
    uninstall,
)


def main(argv: list[str] | None = None) -> None:
    """Run the native messaging host (stdin/stdout loop) or install/uninstall it."""
    p = argparse.ArgumentParser(prog="app.native_host")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="serve native messaging requests on stdin/stdout")
    for name in ("install", "uninstall"):
        sp = sub.add_parser(name)
        sp.add_argument("--browser", action="append", choices=[*WINDOWS_REG_KEYS, "all"],
                        help=f"default: {', '.join(DEFAULT_BROWSERS)}")
        sp.add_argument("--home", type=Path, default=None, help="home dir (for tests)")
        if name == "install":
            sp.add_argument("--ext-id", action="append", default=None,
                            help=f"extension id (default $LLA_EXTENSION_ID or placeholder "
                                 f"{PLACEHOLDER_EXT_ID})")
    a = p.parse_args(argv)
    if a.cmd == "run":
        return run()
    every = tuple(WINDOWS_REG_KEYS if os.name == "nt" else BROWSER_DIRS)
    browsers = every if a.browser and "all" in a.browser else tuple(
        a.browser or DEFAULT_BROWSERS
    )
    if a.cmd == "install":
        for f in install(a.ext_id, browsers, a.home):
            print(f"wrote {f}")
    else:
        for f in uninstall(browsers, a.home):
            print(f"removed {f}")


if __name__ == "__main__":
    main()
