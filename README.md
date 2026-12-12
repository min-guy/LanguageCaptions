# LanguageCaptions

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

The JSON Schemas in `contracts/schema/` are the single source of truth for all types and API/WebSocket messages. Never edit `*/generated/` by hand; changing a contract means editing the schema, running `codegen`, and bumping `CONTRACT_VERSION` (`contracts/schema/version.json`, `packages/shared-types/src/index.ts`, `engine/app/contracts/__init__.py`).
