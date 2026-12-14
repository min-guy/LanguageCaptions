#!/bin/sh
# Desktop-shortcut launcher: rebuilds the desktop app and the workspace packages it uses
# (side panel, engine client…: they're consumed from their dist/ builds), then starts it with the real engine.
cd "$(dirname "$0")/.." || exit 1
export LLA_ENGINE=real
npx --yes pnpm@10 --filter "@lla/desktop..." build >/tmp/lla-desktop-build.log 2>&1 || { notify-send "Language Learning" "Build failed: see /tmp/lla-desktop-build.log" 2>/dev/null; exit 1; }
cd apps/desktop || exit 1
exec npx --yes pnpm@10 start
