// Generates Pydantic v2 models from contracts/schema/*.json into engine/app/contracts/generated/.
import { spawnSync } from "node:child_process";
import { rmSync, mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const out = join(root, "engine", "app", "contracts", "generated");
rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });

const r = spawnSync(
  "uv",
  [
    "run", "--project", join(root, "engine"), "datamodel-codegen",
    "--input", join(root, "contracts", "schema"),
    "--input-file-type", "jsonschema",
    "--output", out,
    "--output-model-type", "pydantic_v2.BaseModel",
    "--target-python-version", "3.12",
    "--use-annotated",
    "--use-standard-collections",
    "--use-union-operator",
    "--field-constraints",
    "--disable-timestamp",
    "--use-schema-description",
    "--use-field-description",
    "--enum-field-as-literal", "all",
    "--collapse-root-models",
  ],
  { stdio: "inherit", cwd: root },
);
if (r.status !== 0) process.exit(r.status ?? 1);
// Package index: re-export every generated model (module name == class name).
const models = readdirSync(out)
  .filter((f) => f.endsWith(".py") && f !== "__init__.py" && f !== "version.py")
  .map((f) => f.slice(0, -3))
  .sort();
const init = [
  "# GENERATED FILE - DO NOT EDIT. Regenerate with `pnpm codegen`.",
  ...models.map((m) => `from .${m} import ${m}`),
  "",
  `__all__ = [${models.map((m) => `"${m}"`).join(", ")}]`,
  "",
].join("\n");
writeFileSync(join(out, "__init__.py"), init);
console.log("gen-py: wrote engine/app/contracts/generated/");
