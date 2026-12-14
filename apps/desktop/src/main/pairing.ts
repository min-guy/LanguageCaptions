import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { parseEngineJson } from "@lla/engine-client";
import type { PairResponse } from "@lla/shared-types";
import { API_BASE_PATH } from "@lla/shared-types";

export const MOCK_DEV_TOKEN = "mock-token-dev";

export interface PairingContext {
  baseUrl: string;
  fetch: typeof fetch;
  /** Engine output lines seen so far (a real engine may print a pairing code). */
  lines: () => string[];
  /** Contents of $XDG_RUNTIME_DIR/lla/engine.json if it exists. */
  readEngineJson: () => string | null;
  env: Record<string, string | undefined>;
  /** Code from the engine's pairing_code file, if readable. */
  readPairingCode?: () => string | undefined;
}

/** Pluggable way for the desktop app to obtain an engine token. Return undefined when manual pairing is needed. */
export interface PairingStrategy {
  name: string;
  acquireToken(ctx: PairingContext): Promise<string | undefined>;
}

/** POST /pair with a code. Shared by the strategies and the manual "enter code" path. */
export async function pairWithCode(baseUrl: string, code: string, f: typeof fetch = fetch): Promise<string> {
  const res = await f(`${baseUrl}${API_BASE_PATH}/pair`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, clientName: "LLA Desktop", clientKind: "desktop" }),
  });
  if (!res.ok) throw new Error(`pairing failed: HTTP ${res.status}`);
  return ((await res.json()) as PairResponse).token;
}

/** The mock engine always accepts `mock-token-dev`. */
export const mockPairing: PairingStrategy = {
  name: "mock",
  acquireToken: async () => MOCK_DEV_TOKEN,
};

type Env = Record<string, string | undefined>;

/** The engine's data dir (same rules as engine/app/store/paths.py): `$LLA_DATA_DIR`, else
 *  Windows `%LOCALAPPDATA%\lla`, else `$XDG_DATA_HOME/lla` (`~/.local/share/lla`). */
export function engineDataDir(env: Env, platform: NodeJS.Platform = process.platform): string {
  if (env.LLA_DATA_DIR) return env.LLA_DATA_DIR;
  const home = env.HOME ?? env.USERPROFILE ?? homedir();
  if (platform === "win32") return join(env.LOCALAPPDATA ?? join(home, "AppData", "Local"), "lla");
  return join(env.XDG_DATA_HOME ?? join(home, ".local", "share"), "lla");
}

/** Folder of the engine discovery file `engine.json` (`$LLA_RUNTIME_DIR`, `$XDG_RUNTIME_DIR/lla`, Windows `<data>/run`). */
export function engineRuntimeDir(env: Env, platform: NodeJS.Platform = process.platform): string | undefined {
  if (env.LLA_RUNTIME_DIR) return env.LLA_RUNTIME_DIR;
  if (platform === "win32") return join(engineDataDir(env, platform), "run");
  return env.XDG_RUNTIME_DIR ? join(env.XDG_RUNTIME_DIR, "lla") : undefined;
}

/** Where the engine keeps its one-time code: `<engine data dir>/pairing_code`. */
export function pairingCodePath(env: Env, platform: NodeJS.Platform = process.platform): string {
  return join(engineDataDir(env, platform), "pairing_code");
}

export function readPairingCodeFile(env: Record<string, string | undefined>): string | undefined {
  try {
    const c = readFileSync(pairingCodePath(env), "utf8").trim();
    return /^\d{6}$/.test(c) ? c : undefined;
  } catch { return undefined; }
}

/**
 * Real engine (2A), in order: LLA_DEV_TOKEN, token in engine.json, LLA_PAIR_CODE, the pairing_code file
 * (same OS user), the "Pairing code: 123456" stderr line. The code is exchanged via POST /pair.
 * If none is available the UI asks the user for a code.
 */
export const realPairing: PairingStrategy = {
  name: "real",
  async acquireToken(ctx) {
    if (ctx.env.LLA_DEV_TOKEN) return ctx.env.LLA_DEV_TOKEN;
    const json = ctx.readEngineJson();
    const found = json ? parseEngineJson(json) : null;
    if (found?.token) return found.token;
    const fromLines = () => ctx.lines().map((l) => /pairing code\D*(\d{6})/i.exec(l)?.[1]).find(Boolean);
    const code = ctx.env.LLA_PAIR_CODE ?? ctx.readPairingCode?.() ?? fromLines();
    if (!code) return undefined;
    // The engine prints its address before startup finishes (language packs load for a few seconds),
    // so retry while it is unreachable or not ready; a 403 (wrong code) or 429 stops immediately.
    for (let i = 0; i < 120; i++) {
      try { return await pairWithCode(ctx.baseUrl, code, ctx.fetch); } catch (e) {
        if (/HTTP 4\d\d/.test(String(e))) return undefined;
        await new Promise((r) => setTimeout(r, 500));
      }
    }
    return undefined;
  },
};
