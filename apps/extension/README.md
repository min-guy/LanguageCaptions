# @lla/extension

WXT + React 19 + TypeScript, Chromium MV3 (Brave primary). Owns the **complete manifest** (`wxt.config.ts`);
later workstreams never edit it (rule 6).

## Commands
```
npx --yes pnpm@10 --filter @lla/extension build      # -> dist/chrome-mv3
npx --yes pnpm@10 --filter @lla/extension typecheck
npx --yes pnpm@10 --filter @lla/extension test
```

## Load unpacked in Brave (or Chromium)
1. `pnpm --filter @lla/extension build`, then open `brave://extensions`, enable **Developer mode**.
2. **Load unpacked** and pick `apps/extension/dist/chrome-mv3`. Note the extension id.
3. Native host (automatic pairing): desktop app **Settings → Browser**, paste the id (the extension's popup shows
   it while not connected) and press **Set up**; or `cd engine && uv run python -m app.native_host install
   --browser detected --ext-id <id>`. Then press **Retry connection** in the extension.
   That page also shows the 6-digit pairing code and engine address for pairing by hand.
4. Without the host / for dev: start the mock engine (`pnpm --filter @lla/mock-engine start`, port 47100),
   open the extension **Options** (or popup), set Engine URL = `http://127.0.0.1:47100` ("Mock engine" button),
   then enter any 6-digit code (e.g. `123456`) and **Pair**. The side panel then shows the fixture transcript.
5. Open the panel: click the toolbar icon / `chrome://extensions/shortcuts`. Alt+L = activate, Alt+Shift+F = study layout.

## Layout (auto-discovered slots, no registry files)
- `src/background/` worker: `engine-connection.ts` (discovery -> pairing -> token in `storage.local` -> WS with
  20 s keepalive + reconnect + re-discovery), `router.ts` (frames by tabId/frameId, panel ports, offscreen),
  `native-discovery.ts` (host `com.lla.engine`: `discover`, `pair`). Extra modules are picked up from
  `session/index.ts` (5B), `activate.ts` (5E), `plugins/<x>/index.ts`, each exporting `setup(ctx)`/default.
- `src/content/` isolated content script (+ `src/content/<feature>/index.ts`, `src/layout/index.ts` default(ctx)).
  Never talks to the engine (A12.1 E5). MAIN-world messages are validated (`parseMainMessage`).
- `src/main-world/` MAIN-world script; installers in `installers/*.ts` (5A) export default(post).
- `src/offscreen/modules/<module>/index.ts` default-exported `OffscreenModule` (echo included); host routes
  `offscreen.start|stop|message|list`.
- `src/sidepanel/` renders `<SidePanel/>` from `@lla/side-panel` on a fixture session; `src/ui/PairingUi.tsx`
  is the options/popup pairing UI.

## Manifest notes
Permissions: sidePanel, tabCapture, offscreen, scripting, storage, webRequest, cookies, nativeMessaging,
webNavigation, unlimitedStorage + activeTab (tabCapture gesture), tabs, alarms (worker wake safety net).
Hosts: `<all_urls>`, `http://127.0.0.1/*`. Commands: `activate` Alt+L, `study-layout` Alt+Shift+F (Chrome command
keys need Ctrl/Alt; a bare "F" is invalid, so the in-page `F` key is a content-script hotkey).
Content scripts: isolated + MAIN (`world: MAIN`), all frames, `document_start`, `match_origin_as_fallback`,
`match_about_blank`. `minimum_chrome_version` 116.
