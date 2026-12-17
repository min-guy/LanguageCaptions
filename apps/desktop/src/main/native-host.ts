import { spawn } from "node:child_process";
import { EXTENSION_ID, type BrowserHost, type BrowserLinkStatus } from "../shared/ipc.js";
import type { LaunchCommand } from "./engine-launcher.js";

/** Chrome extension ids: 32 letters a-p. */
export const EXT_ID_RE = /^[a-p]{32}$/;

export interface RunResult { code: number | null; stdout: string; stderr: string }
export type RunFn = (c: LaunchCommand) => Promise<RunResult>;

/** Run a command to completion (no shell), with a time limit. */
export const runCommand: RunFn = (c) => new Promise((resolve) => {
  let stdout = "", stderr = "";
  const child = spawn(c.cmd, c.args, { cwd: c.cwd, env: c.env, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
  const timer = setTimeout(() => child.kill(), 120_000);
  child.stdout.on("data", (d: Buffer) => { stdout += d.toString(); });
  child.stderr.on("data", (d: Buffer) => { stderr += d.toString(); });
  child.on("error", (e) => { clearTimeout(timer); resolve({ code: -1, stdout, stderr: e.message }); });
  child.on("close", (code) => { clearTimeout(timer); resolve({ code, stdout, stderr }); });
});

export interface BrowserLinkDeps {
  /** `python -m <args>` with the engine's Python; null when there is none (mock mode). */
  python(args: string[]): LaunchCommand | null;
  run?: RunFn;
  pairingCode(): string | undefined;
  engineUrl(): string | undefined;
}

const lastLine = (s: string) => s.trim().split(/\r?\n/).filter(Boolean).pop() ?? "";

/** Native host registrations (`python -m app.native_host status`), the pairing code and the engine address. */
export async function browserLinkStatus(d: BrowserLinkDeps): Promise<BrowserLinkStatus> {
  const pairingCode = d.pairingCode();
  const engineUrl = d.engineUrl();
  const base = { ...(pairingCode ? { pairingCode } : {}), ...(engineUrl ? { engineUrl } : {}) };
  const cmd = d.python(["app.native_host", "status"]);
  if (!cmd) return { available: false, reason: "The mock engine has no browser connection.", hosts: [], ...base };
  const r = await (d.run ?? runCommand)(cmd);
  if (r.code !== 0) return { available: false, reason: `The engine is not set up yet (${lastLine(r.stderr) || `exit ${r.code}`}).`, hosts: [], ...base };
  let hosts: BrowserHost[] = [];
  try { hosts = JSON.parse(lastLine(r.stdout)) as BrowserHost[]; } catch { /* treat as none */ }
  return { available: true, hosts, ...base };
}

/** Register the native host for the installed browsers, allowing `extensionId` plus any extension already allowed. */
export async function installBrowserLink(d: BrowserLinkDeps, extensionId: string): Promise<BrowserLinkStatus> {
  const id = extensionId.trim().toLowerCase();
  if (!EXT_ID_RE.test(id)) throw new Error("That is not an extension ID: it is 32 letters from a to p, shown on the browser's extensions page.");
  const before = await browserLinkStatus(d);
  if (!before.available) throw new Error(before.reason ?? "The engine is not available.");
  const ids = [...new Set([id, ...before.hosts.flatMap((h) => h.extensionIds).filter((x) => EXT_ID_RE.test(x) && x !== "a".repeat(32))])];
  const cmd = d.python(["app.native_host", "install", "--browser", "detected", ...ids.flatMap((x) => ["--ext-id", x])]);
  if (!cmd) throw new Error("The engine is not available.");
  const r = await (d.run ?? runCommand)(cmd);
  if (r.code !== 0) throw new Error(`Could not set up the browser connection: ${lastLine(r.stderr) || `exit ${r.code}`}`);
  return browserLinkStatus(d);
}

/** Set up the browser connection for the extension (its id is fixed) unless every registration already allows it:
 *  run when the engine starts, so the extension connects and pairs by itself. Null when unavailable (mock engine). */
export async function ensureBrowserLink(d: BrowserLinkDeps): Promise<BrowserLinkStatus | null> {
  const st = await browserLinkStatus(d);
  if (!st.available) return null;
  if (st.hosts.length && st.hosts.every((h) => h.launcherExists && h.extensionIds.includes(EXTENSION_ID))) return st;
  return installBrowserLink(d, EXTENSION_ID);
}
