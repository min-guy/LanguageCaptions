# Rules for implementation agents

Repo: /home/minarch/Projects/LanguageLearningApp, git branch `iteration`. The spec is `PRODUCTION_PLAN.md`
(read "How to use this document" lines 16-58, your workstream card, and the Part A sections it lists).

## Never
- Never commit, push, switch branches or rewrite git history. The coordinator commits.
- Never edit files outside the paths your brief says you OWN. Other agents are editing in parallel.
- Never edit `contracts/schema/*`, generated code (`packages/shared-types/src/generated`, `engine/app/contracts/generated`)
  or `CONTRACT_VERSION`. If a contract is missing something, write it under "Contract requests" in your report,
  and meanwhile add a local, clearly marked type/model in your own folder.
- Never download multi-GB AI model weights. Small data (< ~300 MB) needed by your feature is OK; register it as an
  asset per §A13.2. Tests must not need the network: mark network tests `@pytest.mark.download` (Python) and keep
  them out of the default vitest run.

## Tooling
- pnpm is not installed globally: use `npx --yes pnpm@10 ...` (in zsh scripts define `P(){ npx --yes pnpm@10 "$@"; }`).
- Engine: `cd engine && uv run pytest && uv run ruff check . && uv run mypy app tests` must stay green.
  Add Python deps with `cd engine && uv add <pkg>` (dev: `uv add --dev`). Other agents also add deps; if `uv add`
  fails due to a concurrent change, retry.
- TS packages: package names `@lla/<name>`, `"type": "module"`, ESM imports with `.js` extensions in tsc-built
  packages, build with tsc or Vite, test with vitest. Depend on workspace packages via `workspace:*`.
  Each package should have `build`, `typecheck`, `test` and (optionally) `lint` scripts.
- Existing building blocks: `@lla/shared-types` (all contract types, CONTRACT_VERSION), `@lla/adapters-core`
  (PlayerAdapter/SiteAdapter/PlayerControls/OffscreenModule + `collectModules` glob helper), `@lla/mock-engine`
  (tools/mock-engine, fixture-backed engine, `startMockEngine()`; token `mock-token-dev` always works),
  `fixtures/` (episodes per language, subtitle samples), engine: `app.contracts` (Pydantic models),
  `app.api.routes.<feature>` (auto-discovered, routers exposing `router`), `app.jobs.kinds.<kind>`,
  `app.subtitles.stages.<nn>_<name>` (exposing `STAGE`), `app.langpacks` (LanguagePack/BaseLanguagePack/registry),
  `app.ai.backend` (ModelBackend/Placement), `app.store.migrate`.
- Machine: CachyOS, RTX 3050 4 GB, 16 GB RAM, Java/ffmpeg/fpcalc installed; no yt-dlp/deno/llama-server/brave
  binaries on PATH (install Python-side tools like yt-dlp via uv; detect binaries at runtime and degrade with a clear
  error instead of crashing).

## Report back
Files created, commands that pass, deviations from the plan, contract requests, deps added, and what is left.
Keep the report short.
