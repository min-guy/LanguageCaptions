#!/usr/bin/env node
/**
 * Package the desktop app as an installer (electron-builder).
 *
 *   node scripts/package.mjs [--win|--linux] [--dir]
 *
 * Expects `pnpm --filter "@lla/desktop..." build` to have run (out/ exists) and the platform tools in
 * `vendor/<platform>/bin` (Windows: uv.exe, ffmpeg.exe, ffprobe.exe, llama-server.exe + its DLLs, and a Java runtime
 * in jre/; see .github/workflows/windows.yml).
 *
 * electron-vite already bundles everything the app needs into out/, so the app is packaged from a staging folder
 * with a dependency-free package.json (electron-builder cannot follow pnpm `workspace:*` links). The engine's
 * Python source and uv.lock go to resources/engine; on first start the app runs `uv sync` to build the engine
 * environment in the user's data folder (see src/main/engine-launcher.ts, `Bundle`).
 */
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Arch, build, Platform } from "electron-builder";

const here = dirname(fileURLToPath(import.meta.url));
const app = resolve(here, "..");
const repo = resolve(app, "..", "..");
const args = process.argv.slice(2);
const win = args.includes("--win") || (!args.includes("--linux") && process.platform === "win32");
const plat = win ? "win" : "linux";

if (!existsSync(join(app, "out", "main", "index.js"))) throw new Error("out/ missing: build the desktop app first");
const vendor = join(app, "vendor", plat, "bin");
// The installed app builds its engine environment with this uv on first start (see .github/workflows/ci.yml, windows.yml).
const uv = join(vendor, win ? "uv.exe" : "uv");
if (!existsSync(uv)) throw new Error(`${uv} missing: fetch the bundled tools first (see .github/workflows/${win ? "windows" : "ci"}.yml)`);

const pkg = JSON.parse(readFileSync(join(app, "package.json"), "utf8"));
const electronVersion = createRequire(join(app, "package.json"))("electron/package.json").version;
const version = process.env.LLA_VERSION ?? (pkg.version === "0.0.0" ? "0.1.0" : pkg.version);

const stage = join(app, "release", "stage");
rmSync(stage, { recursive: true, force: true });
mkdirSync(stage, { recursive: true });
cpSync(join(app, "out"), join(stage, "out"), { recursive: true });
writeFileSync(join(stage, "package.json"), JSON.stringify({
  name: "language-captions", productName: "LanguageCaptions", version, type: "module",
  description: "Learn languages from video with interactive subtitles", author: "LanguageCaptions",
  main: "out/main/index.js",
}, null, 2));

// Engine source for resources/engine (no tests, caches or virtualenvs).
const engineStage = join(app, "release", "engine");
rmSync(engineStage, { recursive: true, force: true });
const skip = /(__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|[\\/]tests?[\\/]?$|\.venv)/;
cpSync(join(repo, "engine", "app"), join(engineStage, "app"), { recursive: true, filter: (s) => !skip.test(s) });
for (const f of ["pyproject.toml", "uv.lock", ".python-version"]) cpSync(join(repo, "engine", f), join(engineStage, f));

const extraResources = [{ from: engineStage, to: "engine" }];
if (existsSync(vendor)) extraResources.push({ from: vendor, to: "bin" });

await build({
  projectDir: stage,
  targets: (win ? Platform.WINDOWS : Platform.LINUX).createTarget(args.includes("--dir") ? "dir" : win ? "nsis" : "AppImage", Arch.x64),
  config: {
    appId: "app.languagecaptions.desktop",
    productName: "LanguageCaptions",
    electronVersion,
    directories: { output: join(app, "release", plat) },
    files: ["out/**/*", "package.json"],
    extraResources,
    asar: true,
    npmRebuild: false,
    win: { target: "nsis", artifactName: "LanguageCaptions-Setup-${version}.${ext}" },
    nsis: { oneClick: false, perMachine: false, allowToChangeInstallationDirectory: true, createDesktopShortcut: true },
    linux: { target: "AppImage", category: "Education" },
  },
});
console.log(`installer written to ${join(app, "release", plat)}`);
