// Generates TypeScript types from contracts/schema/*.json into packages/shared-types/src/generated/.
import { compile } from "json-schema-to-typescript";
import { readdirSync, writeFileSync, mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const schemaDir = join(root, "contracts", "schema");
const outDir = join(root, "packages", "shared-types", "src", "generated");

const names = readdirSync(schemaDir)
  .filter((f) => f.endsWith(".json"))
  .map((f) => f.slice(0, -5))
  .sort();

// One synthetic root that references every schema file so shared types are emitted exactly once.
const bundle = {
  title: "ContractsBundle",
  type: "object",
  additionalProperties: false,
  properties: Object.fromEntries(names.map((n) => [n, { $ref: `${n}.json` }])),
};

const banner =
  "/* eslint-disable */\n/**\n * GENERATED FILE - DO NOT EDIT.\n * Source: contracts/schema/*.json. Regenerate with `pnpm codegen`.\n */";

let ts = await compile(bundle, "ContractsBundle", {
  cwd: schemaDir,
  bannerComment: banner,
  additionalProperties: false,
  format: true,
  unreachableDefinitions: false,
  strictIndexSignatures: false,
});
// The synthetic root is an implementation detail.
ts = ts.replace(/export interface ContractsBundle \{[\s\S]*?\n\}\n/, "");

rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });
writeFileSync(join(outDir, "contracts.ts"), ts.trimEnd() + "\n");
writeFileSync(join(outDir, "index.ts"), `${banner}\nexport * from "./contracts.js";\n`);
console.log(`gen-ts: wrote ${names.length} schemas -> packages/shared-types/src/generated/`);
