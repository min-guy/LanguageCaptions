import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/** Walk up from this file until `rel` exists (works from src/ and dist/). */
function findUp(rel: string): string {
  let dir = dirname(fileURLToPath(import.meta.url));
  for (let i = 0; i < 8; i++) {
    const p = join(dir, rel);
    if (existsSync(p)) return p;
    dir = dirname(dir);
  }
  throw new Error(`cannot locate ${rel} above ${fileURLToPath(import.meta.url)}`);
}
export const FIXTURES_DIR = findUp("fixtures/episodes").replace(/\/episodes$/, "");
export const SCHEMA_DIR = findUp("contracts/schema");
