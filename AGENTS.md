# AGENTS.md

## Workspace structure

- **pnpm monorepo**: `apps/*`, `packages/*`, `packages/adapters/*` — all TypeScript. `packages/adapters/sites/*` are per-site adapters (auto-discovered, no registry file).
- **Not pnpm-managed** (separate toolchains):
  - `engine/`: Python FastAPI server managed with `uv`. Entry point: `app/main.py`. Runs on **127.0.0.1 only**. All commands from within `engine/` use `uv run ...`.
  - `data-pipeline/`: Python (`uv`) — builds dictionary DB, not part of the app runtime.
- **Key packages**:
  - `@lla/shared-types` — generated contract types. **Never edit by hand**; regenerate via codegen (see below).
  - `@lla/engine-client` — typed HTTP+WS client between apps and engine.
  - `@lla/side-panel`, `@lla/ui-kit` — shared React components used by both desktop and extension.

## Essential commands (run from repo root unless noted)

| Task | Command | Notes |
|------|---------|-------|
| Install all TS deps | `pnpm install --frozen-lockfile` | **Required before any build/typecheck/test in apps or packages** |
| Full CI-style check | `pnpm lint && pnpm build && pnpm typecheck && pnpm test` | Same order as GitHub Actions |
| TypeScript only | `pnpm typecheck` | Runs recursively across all packages/apps |
| Engine checks (from `engine/`) | `uv run ruff check .` → `uv run mypy app tests` → `uv run pytest` | Requires system deps: `ffmpeg`, `libchromaprint-tools` |
| Desktop dev server | `(in apps/desktop) pnpm dev` or `pnpm dev:mock` (uses mock engine, no real Python needed) | |
| Extension dev (WXT) | `(in apps/extension) pnpm dev` | Opens extension in browser auto-reload mode |
| Codegen contracts | `pnpm codegen` | Regenerates TS + Pydantic from JSON schemas |
| Verify codegen up-to-date | `pnpm codegen:check -- --git` | Runs first in CI; fails if generated files drift |

### Non-obvious command gotchas

- **Extension typecheck** is not plain `tsc`: use the script `(in apps/extension) pnpm typecheck`, which runs `wxt prepare && tsc --noEmit`. Calling bare `npx tsc` resolves to a different package/config.
- Engine tests require system-level tools (`ffmpeg`) that are installed in CI but may not be present on all machines; if you hit missing-binary errors during engine work, install them first.

## Contracts & generated code (critical)

All types crossing the engine⇄app boundary live as JSON Schemas in `contracts/schema/`.
- After changing any schema: run **`pnpm codegen`**, then commit both updated schemas and regenerated files (`packages/shared-types/src/generated/*`, `engine/app/contracts/generated/*`).
- Generated code is treated like build output — **do not hand-edit**; fix the schema, re-run codegen.

## Architecture rules that affect daily work

1. **The engine owns all data and heavy processing.** Apps are views; they talk HTTP+WS to `127.0.0.1:<port>` with a bearer token from the pairing flow (`POST /api/v1/pair`).
2. **Only the extension's background worker talks to the engine**, not the content script directly (content scripts inject into pages, background worker has network authority). For offline-ingest flows that need in-page credentials/cookies, use the dedicated `download.*` paths through the content-script bridge instead of routing around it.
3. **Auto-discovery over registries**: per-site adapters and engine API routes are loaded from folders by convention — add a file in the right place rather than updating an import list.

## Cross-task memory

- **[planning.md](planning.md)** is the durable note-store for active work (currently: removing Cloudflare/DRM download limitations on reanime.cz). **Read it first** when starting any session that involves downloads, ingest, or reanime.cz-related changes — it tracks hypotheses, acceptance criteria and which phases are in flight.
- **[LEFTOVERS.md](LEFTOVERS.md)** lists what is still open after Phases 0–8 of the main build; useful for scope checks ("is this thing already built / planned?").

## Testing & verification notes

- In-page download diagnostics are logged with prefix `[CF DIAG]` (see `content/ingest/index.ts`): they appear both in the DevTools console **and** as the error text shown in the SaveOffline panel, so they can be copied without opening DevTools.
- Unit tests use Vitest across TS packages; there is also an offline engine test script (`scripts/offline-test.sh`) that verifies the whole Python stack works with network access disabled — run it when changing anything under `engine/app/net.py` or job queue logic.
