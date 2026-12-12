import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import Ajv2020 from "ajv/dist/2020.js";
import { SCHEMA_DIR } from "./paths.js";

const AjvCtor = (Ajv2020 as unknown as { default?: typeof Ajv2020 }).default ?? Ajv2020;
// strict:false: schemas carry the non-standard `x-direction` and `discriminator` annotations.
const ajv = new AjvCtor({ strict: false, allErrors: true });
for (const f of readdirSync(SCHEMA_DIR).filter((f) => f.endsWith(".json"))) {
  ajv.addSchema(JSON.parse(readFileSync(join(SCHEMA_DIR, f), "utf8")), f);
}

export const CONTRACT_VERSION: number = JSON.parse(readFileSync(join(SCHEMA_DIR, "version.json"), "utf8")).const;

export interface ValidationResult { ok: boolean; errors: string[] }

export function validate(schema: string, data: unknown): ValidationResult {
  const fn = ajv.getSchema(`${schema}.json`);
  if (!fn) throw new Error(`unknown schema ${schema}`);
  const ok = fn(data) as boolean;
  return { ok, errors: ok ? [] : (fn.errors ?? []).map((e) => `${e.instancePath || "/"} ${e.message}`) };
}
