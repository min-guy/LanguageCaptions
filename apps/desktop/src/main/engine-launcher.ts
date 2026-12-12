import { EventEmitter } from "node:events";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { spawn as nodeSpawn } from "node:child_process";
import type { Readable } from "node:stream";
import { API_BASE_PATH } from "@lla/shared-types";
import type { EngineInfo, EngineMode } from "../shared/ipc.js";
import { mockPairing, pairWithCode, readPairingCodeFile, realPairing, type PairingStrategy } from "./pairing.js";

export interface ChildLike extends EventEmitter {
  pid?: number | undefined;
  stdout: Readable | null;
  stderr: Readable | null;
  kill(signal?: NodeJS.Signals | number): boolean;
}
export type SpawnFn = (cmd: string, args: string[], opts: { cwd?: string; env: NodeJS.ProcessEnv; stdio: ["ignore", "pipe", "pipe"] }) => ChildLike;

export interface BackoffOptions { minMs: number; maxMs: number; factor: number }
export const DEFAULT_BACKOFF: BackoffOptions = { minMs: 500, maxMs: 30_000, factor: 2 };
/** Exponential restart delay for the n-th consecutive failure (0-based). */
export const backoffDelay = (attempt: number, o: BackoffOptions = DEFAULT_BACKOFF): number => Math.min(o.maxMs, Math.round(o.minMs * o.factor ** attempt));

export interface LaunchCommand { cmd: string; args: string[]; cwd: string; env: NodeJS.ProcessEnv }

/** What to spawn for each engine mode. Pure, so it can be unit-tested. */
export function buildCommand(mode: EngineMode, o: { repoRoot: string; execPath: string; env: NodeJS.ProcessEnv; exists?: (p: string) => boolean }): LaunchCommand {
  const exists = o.exists ?? existsSync;
  if (mode === "real") {
    return { cmd: o.env.LLA_UV ?? "uv", args: ["run", "--project", join(o.repoRoot, "engine"), "python", "-m", "app.main", "--port", "0"], cwd: o.repoRoot, env: o.env };
  }
  const dir = join(o.repoRoot, "tools", "mock-engine");
  const built = join(dir, "dist", "cli.js");
  // Run with Electron's own Node runtime so no system `node` is needed.
  const env = { ...o.env, ELECTRON_RUN_AS_NODE: "1" };
  if (exists(built)) return { cmd: o.execPath, args: [built, "--port", "0"], cwd: dir, env };
  return { cmd: o.execPath, args: ["--import", "tsx", join(dir, "src", "cli.ts"), "--port", "0"], cwd: dir, env };
}

/** Extract the engine base URL from one stdout line (real: JSON {host,port}; mock: "listening on http://..."). */
export function parseBaseUrl(line: string): string | undefined {
  const t = line.trim();
  if (t.startsWith("{")) {
    try {
      const j = JSON.parse(t) as { host?: string; port?: number };
      if (typeof j.port === "number") return `http://${j.host ?? "127.0.0.1"}:${j.port}`;
    } catch { /* not JSON */ }
  }
  return /listening on (http:\/\/[^\s/]+)/.exec(t)?.[1];
}

export interface LauncherOptions {
  mode: EngineMode;
  repoRoot: string;
  execPath?: string;
  env?: NodeJS.ProcessEnv;
  spawn?: SpawnFn;
  fetch?: typeof fetch;
  setTimeout?: typeof setTimeout;
  clearTimeout?: typeof clearTimeout;
  pairing?: PairingStrategy;
  backoff?: BackoffOptions;
  /** Give up on a start that prints no address after this long. */
  startTimeoutMs?: number;
  /** A run lasting this long resets the crash counter. */
  healthyAfterMs?: number;
  /** Poll GET /health; kill the engine after `healthFailures` consecutive failures. 0 disables. */
  healthIntervalMs?: number;
  healthFailures?: number;
  readEngineJson?: () => string | null;
}

/** Starts, monitors and restarts (exponential backoff) the engine process. Emits "info" with EngineInfo. */
export class EngineLauncher extends EventEmitter {
  private info: EngineInfo;
  private child: ChildLike | null = null;
  private lines: string[] = [];
  private stopped = true;
  private timers = new Set<unknown>();
  private healthTimer: unknown;
  private healthMisses = 0;
  private generation = 0;
  private readonly o: Required<Pick<LauncherOptions, "startTimeoutMs" | "healthyAfterMs" | "healthIntervalMs" | "healthFailures">> & LauncherOptions;

  constructor(opts: LauncherOptions) {
    super();
    this.o = { startTimeoutMs: 30_000, healthyAfterMs: 20_000, healthIntervalMs: 5_000, healthFailures: 3, ...opts };
    this.info = { mode: opts.mode, status: "stopped", restarts: 0 };
  }

  get current(): EngineInfo { return { ...this.info, log: this.lines.slice(-50) }; }

  private set(patch: Partial<EngineInfo>): void {
    this.info = { ...this.info, ...patch };
    this.emit("info", this.current);
  }
  private setT(fn: () => void, ms: number): unknown {
    const t = (this.o.setTimeout ?? setTimeout)(() => { this.timers.delete(t); fn(); }, ms);
    this.timers.add(t);
    return t;
  }
  private clearTimers(): void {
    for (const t of this.timers) (this.o.clearTimeout ?? clearTimeout)(t as never);
    this.timers.clear();
    if (this.healthTimer !== undefined) { clearInterval(this.healthTimer as never); this.healthTimer = undefined; }
  }

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    this.launch();
  }

  async stop(): Promise<void> {
    this.stopped = true;
    this.clearTimers();
    this.generation++;
    const c = this.child;
    this.child = null;
    c?.kill("SIGTERM");
    this.set({ status: "stopped", token: undefined, baseUrl: undefined, pid: undefined });
  }

  /** Kill and start again immediately (resets the backoff). */
  restart(): void {
    this.stopped = true;
    this.clearTimers();
    this.generation++;
    this.child?.kill("SIGTERM");
    this.child = null;
    this.info = { ...this.info, restarts: 0 };
    this.stopped = false;
    this.launch();
  }

  /** Manual pairing with a code shown by the engine. */
  async pair(code: string): Promise<EngineInfo> {
    if (!this.info.baseUrl) throw new Error("engine is not running");
    const token = await pairWithCode(this.info.baseUrl, code, this.o.fetch ?? fetch);
    this.set({ token });
    return this.current;
  }

  private launch(): void {
    const gen = ++this.generation;
    const env = this.o.env ?? process.env;
    const c = buildCommand(this.o.mode, { repoRoot: this.o.repoRoot, execPath: this.o.execPath ?? process.execPath, env });
    this.lines = [];
    this.set({ status: this.info.restarts > 0 ? "restarting" : "starting", error: undefined, nextRetryMs: undefined, token: undefined, baseUrl: undefined });
    let child: ChildLike;
    try {
      child = (this.o.spawn ?? (nodeSpawn as unknown as SpawnFn))(c.cmd, c.args, { cwd: c.cwd, env: c.env, stdio: ["ignore", "pipe", "pipe"] });
    } catch (e) { return this.crashed(gen, `spawn failed: ${(e as Error).message}`); }
    this.child = child;
    this.set({ pid: child.pid });
    let addressed = false;
    const onLine = (line: string) => {
      if (gen !== this.generation) return;
      this.lines.push(line);
      if (this.lines.length > 200) this.lines.shift();
      if (!addressed) {
        const baseUrl = parseBaseUrl(line);
        if (baseUrl) { addressed = true; void this.onAddress(gen, baseUrl); }
      }
    };
    for (const s of [child.stdout, child.stderr]) {
      if (!s) continue;
      let buf = "";
      s.setEncoding?.("utf8");
      s.on("data", (d: string | Buffer) => {
        buf += d.toString();
        let i: number;
        while ((i = buf.indexOf("\n")) >= 0) { onLine(buf.slice(0, i).replace(/\r$/, "")); buf = buf.slice(i + 1); }
      });
    }
    child.on("error", (e: Error) => this.crashed(gen, e.message));
    child.on("exit", (code: number | null, sig: string | null) => this.crashed(gen, `engine exited (${sig ?? code})`));
    this.setT(() => {
      if (gen === this.generation && !addressed) { child.kill("SIGKILL"); this.crashed(gen, "engine did not report an address in time"); }
    }, this.o.startTimeoutMs);
  }

  private async onAddress(gen: number, baseUrl: string): Promise<void> {
    const strategy = this.o.pairing ?? (this.o.mode === "mock" ? mockPairing : realPairing);
    const env = this.o.env ?? process.env;
    let token: string | undefined;
    try {
      token = await strategy.acquireToken({
        baseUrl, fetch: this.o.fetch ?? fetch, lines: () => this.lines, env, readPairingCode: () => readPairingCodeFile(env),
        readEngineJson: this.o.readEngineJson ?? (() => {
          const dir = env.XDG_RUNTIME_DIR;
          try { return dir ? readFileSync(join(dir, "lla", "engine.json"), "utf8") : null; } catch { return null; }
        }),
      });
    } catch { /* manual pairing */ }
    if (gen !== this.generation) return;
    this.set({ status: "running", baseUrl, ...(token ? { token } : {}) });
    this.setT(() => { if (gen === this.generation) this.info = { ...this.info, restarts: 0 }; }, this.o.healthyAfterMs);
    this.startHealth(gen, baseUrl);
  }

  private startHealth(gen: number, baseUrl: string): void {
    if (!this.o.healthIntervalMs) return;
    this.healthMisses = 0;
    this.healthTimer = setInterval(async () => {
      if (gen !== this.generation) return;
      try {
        const r = await (this.o.fetch ?? fetch)(`${baseUrl}${API_BASE_PATH}/health`);
        if (!r.ok) throw new Error(String(r.status));
        this.healthMisses = 0;
      } catch {
        if (++this.healthMisses >= this.o.healthFailures && gen === this.generation) {
          this.child?.kill("SIGKILL");
          this.crashed(gen, "engine stopped answering /health");
        }
      }
    }, this.o.healthIntervalMs);
  }

  private crashed(gen: number, error: string): void {
    if (gen !== this.generation || this.stopped) return;
    this.generation++; // invalidate this run's handlers
    this.clearTimers();
    this.child = null;
    const delay = backoffDelay(this.info.restarts, this.o.backoff);
    this.set({ status: "restarting", error, restarts: this.info.restarts + 1, nextRetryMs: delay, token: undefined, baseUrl: undefined, pid: undefined });
    this.setT(() => { if (!this.stopped) this.launch(); }, delay);
  }
}
