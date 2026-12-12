#!/bin/sh
# Desktop-shortcut launcher: rebuilds the desktop app (a few seconds) and starts it with the real engine.
cd "$(dirname "$0")/../apps/desktop" || exit 1
export LLA_ENGINE=real
npx --yes pnpm@10 build >/tmp/lla-desktop-build.log 2>&1 || { notify-send "Language Learning" "Build failed: see /tmp/lla-desktop-build.log" 2>/dev/null; exit 1; }
exec npx --yes pnpm@10 start
