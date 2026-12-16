# LanguageCaptions

Learn a language from video: interactive subtitles with word lookup, readings (furigana, pinyin, romanization) above
new words, every word or on hover, in subtitles and on review cards, OCR of burned-in subtitles in every studied language
(it finds where they are on screen), saved vocabulary, grammar patterns counted in your videos and spaced-repetition
review. A stronger computer on your home network can do speech recognition, translation and the AI assistant. Subtitles are translated line by line with context (a local model or,
opt-in, Gemini with your own key), and whole folders can be translated ahead of time for offline watching. Runs fully locally: a Python engine plus a desktop app (Electron)
and a browser extension (Brave/Chromium). Runs on Linux and Windows (Windows installer and Linux AppImage built in CI). Languages studied: Japanese, Chinese, Korean, Vietnamese, German, Russian.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the system is built, what each folder does, how data flows.
- [docs/MAINTAINING.md](docs/MAINTAINING.md): what it runs on, languages and libraries, commands, and how to
  maintain each part (engine, language packs, dictionary, AI models, apps, CI).
- [apps/extension/README.md](apps/extension/README.md): extension layout and loading it in the browser.
- [PRODUCTION_PLAN.md](PRODUCTION_PLAN.md): the original detailed specification (the `§A…` references in code).

## Build and test

Requirements: Node 20+, [uv](https://docs.astral.sh/uv/) (Python >= 3.12). pnpm is run through `npx` if not installed globally (the repo pins `pnpm@10.34.10`).

```sh
npx --yes pnpm@10 install            # JS dependencies
npx --yes pnpm@10 codegen            # contracts/schema/*.json -> TS (packages/shared-types) + Pydantic (engine/app/contracts)
npx --yes pnpm@10 build              # build all TS packages
npx --yes pnpm@10 typecheck
npx --yes pnpm@10 codegen:check      # fails if generated files are out of date (add `-- --git` in CI)
(cd engine && uv run pytest)         # engine tests
(cd engine && uv run ruff check . && uv run mypy app tests)
```

Desktop installer: `node apps/desktop/scripts/package.mjs --win` (or `--linux`) after building; see
[docs/MAINTAINING.md](docs/MAINTAINING.md#windows-build). CI uploads the Windows installer and the Linux AppImage as artifacts.

The JSON Schemas in `contracts/schema/` are the single source of truth for all types and API/WebSocket messages. Never edit `*/generated/` by hand; changing a contract means editing the schema, running `codegen`, and bumping `CONTRACT_VERSION` (`contracts/schema/version.json`, `packages/shared-types/src/index.ts`, `engine/app/contracts/__init__.py`).
