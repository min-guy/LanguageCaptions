// Fails if running codegen changes any generated file (or if generated files are missing from git with --git).
// Default: compares file contents before/after regeneration (works before the first commit).
// With --git (CI): additionally fails on `git diff` / untracked files under the generated paths.
import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync, statSync, existsSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const generated = ["packages/shared-types/src/generated", "engine/app/contracts/generated"];

function snapshot() {
  const snap = new Map();
  const walk = (dir) => {
    if (!existsSync(dir)) return;
    for (const e of readdirSync(dir)) {
      if (e === "__pycache__" || e.endsWith(".pyc")) continue; // Python's bytecode cache (git-ignored; codegen clears it)
      const p = join(dir, e);
      if (statSync(p).isDirectory()) walk(p);
      else snap.set(relative(root, p), readFileSync(p, "utf8"));
    }
  };
  generated.forEach((g) => walk(join(root, g)));
  return snap;
}

const before = snapshot();
const gen = spawnSync(process.execPath, [join(root, "contracts/codegen/run.mjs")], { stdio: "inherit" });
if (gen.status !== 0) process.exit(gen.status ?? 1);
const after = snapshot();

const changed = [];
for (const k of new Set([...before.keys(), ...after.keys()])) {
  if (before.get(k) !== after.get(k)) changed.push(k);
}
if (before.size === 0) changed.push("(no generated files existed)");
if (changed.length) {
  console.error("codegen:check FAILED. Out-of-date generated files:\n  " + changed.join("\n  "));
  process.exit(1);
}

if (process.argv.includes("--git")) {
  const diff = spawnSync("git", ["diff", "--exit-code", "--", ...generated], { cwd: root, stdio: "inherit" });
  const untracked = spawnSync("git", ["ls-files", "--others", "--exclude-standard", "--", ...generated], { cwd: root, encoding: "utf8" });
  if (diff.status !== 0 || untracked.stdout.trim()) {
    console.error("codegen:check FAILED. Generated files differ from git:\n" + untracked.stdout);
    process.exit(1);
  }
}
console.log("codegen:check OK");
