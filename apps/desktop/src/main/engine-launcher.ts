import { EventEmitter } from "node:events";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { spawn as nodeSpawn } from "node:child_process";
import type { Readable } from "node:stream";
import { API_BASE_PATH } from "@lla/shared-types";
import type { EngineInfo, EngineMode } from "../shared/ipc.js";
import { engineDataDir, engineRuntimeDir, mockPairing, pairWithCode, readPairingCodeFile, realPairing, type PairingStrategy } from "./pairing.js";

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
    return { cmd: o.env.LLA_UV ?? "uv", args: ["run", "--project", join(o.repoRoot, "engine"), "python", "-m", "app.main", "--port", "auto"], cwd: o.repoRoot, env: o.env };
  }
  const dir = join(o.repoRoot, "tools", "mock-engine");
  const built = join(dir, "dist", "cli.js");
  // Run with Electron's own Node runtime so no system `node` is needed.
  const env = { ...o.env, ELECTRON_RUN_AS_NODE: "1" };
  if (exists(built)) return { cmd: o.execPath, args: [built, "--port", "0"], cwd: dir, env };
  return { cmd: o.execPath, args: ["--import", "tsx", join(dir, "src", "cli.ts"), "--port", "0"], cwd: dir, env };
}

/** Dev checkout, real engine: `uv sync` of `<repo>/engine` before `uv run`. The first sync downloads Python and
 *  several GB of packages, far longer than the start timeout, so it runs as its own step without a time limit. */
export function devSyncCommand(o: { repoRoot: string; env: NodeJS.ProcessEnv }): LaunchCommand {
  return { cmd: o.env.LLA_UV ?? "uv", args: ["sync", "--project", join(o.repoRoot, "engine")], cwd: o.repoRoot, env: o.env };
}

/**
 * Installed (packaged) app: the engine's Python source ships in `<resources>/engine`, with `uv` and the tools
 * (ffmpeg, fpcalc) in `<resources>/bin`. On first start (and after an update changes uv.lock) `uv sync` builds
 * the engine's Python environment in `<data>/engine-env` (uv downloads Python itself); the engine then runs
 * from that environment.
 */
export interface Bundle {
  resources: string; dataDir: string; platform: NodeJS.Platform;
  /** The app's own Electron binary: run with ELECTRON_RUN_AS_NODE=1 it is Node, which yt-dlp uses for YouTube. */
  node?: string;
}

const exe = (b: Bundle, name: string) => (b.platform === "win32" ? `${name}.exe` : name);

/** Environment for the bundled engine: `bin` (uv, ffmpeg, llama-server) and the bundled Java runtime `bin/jre`
 *  come first on PATH; `JAVA_HOME` points at that runtime when it is shipped (VnCoreNLP loads it via pyjnius). */
export function bundleEnv(b: Bundle, env: NodeJS.ProcessEnv, exists: (p: string) => boolean = existsSync): NodeJS.ProcessEnv {
  const bin = join(b.resources, "bin");
  const jre = join(bin, "jre");
  const hasJre = exists(join(jre, "bin", exe(b, "java")));
  const sep = b.platform === "win32" ? ";" : ":";
  const pathKey = Object.keys(env).find((k) => k.toUpperCase() === "PATH") ?? "PATH";
  const front = hasJre ? `${bin}${sep}${join(jre, "bin")}` : bin;
  return {
    ...env,
    [pathKey]: `${front}${sep}${env[pathKey] ?? ""}`,
    ...(hasJre ? { JAVA_HOME: jre } : {}),
    LLA_BUNDLE_BIN: bin,
    ...(b.node ? { LLA_NODE: b.node, ELECTRON_RUN_AS_NODE: "1" } : {}),
    UV_PROJECT_ENVIRONMENT: join(b.dataDir, "engine-env"),
    UV_PYTHON_INSTALL_DIR: join(b.dataDir, "python"),
    UV_CACHE_DIR: env.UV_CACHE_DIR ?? join(b.dataDir, "uv-cache"),
    UV_PYTHON_PREFERENCE: "only-managed",
    PYTHONUTF8: "1",
  };
}

/** `uv sync` that (re)builds the engine environment of an installed app. Uses the bundled uv; if the package was
 *  built without it (no vendor/<platform>/bin), `$LLA_UV` or `uv` on PATH instead of failing every start. */
export function syncCommand(b: Bundle, env: NodeJS.ProcessEnv, exists: (p: string) => boolean = existsSync): LaunchCommand {
  const bundled = join(b.resources, "bin", exe(b, "uv"));
  return {
    cmd: exists(bundled) ? bundled : (env.LLA_UV ?? "uv"),
    args: ["sync", "--frozen", "--no-dev", "--no-editable", "--project", join(b.resources, "engine")],
    cwd: b.dataDir, env: bundleEnv(b, env),
  };
}

/** Run the engine from the synced environment. */
export function bundledEngineCommand(b: Bundle, env: NodeJS.ProcessEnv): LaunchCommand {
  const envDir = join(b.dataDir, "engine-env");
  const py = b.platform === "win32" ? join(envDir, "Scripts", "python.exe") : join(envDir, "bin", "python");
  return { cmd: py, args: ["-m", "app.main", "--port", "auto"], cwd: b.dataDir, env: bundleEnv(b, env) };
}

/** Stamp of the shipped uv.lock: the environment is rebuilt when it changes. */
export function lockStamp(b: Bundle, read: (p: string) => string = (p) => readFileSync(p, "utf8")): string {
  return createHash("sha256").update(read(join(b.resources, "engine", "uv.lock"))).digest("hex");
}
const stampFile = (b: Bundle) => join(b.dataDir, "engine-env", ".lla-lock-stamp");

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
  /** Set for the installed app (see `Bundle`). */
  bundle?: Bundle;
  /** Stop a child and its subprocesses (default: Windows `taskkill /T /F`, else a signal). */
  killTree?: (child: ChildLike, signal: NodeJS.Signals) => void;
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
  /** Dev checkout: the engine environment was synced by this launcher (again after a manual restart). */
  private devSynced = false;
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
    if (c) this.kill(c, "SIGTERM");
    this.set({ status: "stopped", token: undefined, baseUrl: undefined, pid: undefined });
  }

  /** Kill and start again immediately (resets the backoff). */
  restart(): void {
    this.stopped = true;
    this.clearTimers();
    this.generation++;
    if (this.child) this.kill(this.child, "SIGTERM");
    this.child = null;
    this.info = { ...this.info, restarts: 0 };
    this.devSynced = false;
    this.stopped = false;
    this.launch();
  }

  /** Run `python -m <args>` with the engine's Python (null in mock mode, which has none). */
  pythonCommand(args: string[]): LaunchCommand | null {
    if (this.o.mode !== "real") return null;
    const env = this.o.env ?? process.env;
    const b = this.o.bundle;
    if (b) return { ...bundledEngineCommand(b, env), args: ["-m", ...args] };
    const dev = buildCommand("real", { repoRoot: this.o.repoRoot, execPath: this.o.execPath ?? process.execPath, env });
    return { ...dev, args: ["run", "--project", join(this.o.repoRoot, "engine"), "python", "-m", ...args] };
  }

  /** Manual pairing with a code shown by the engine. */
  async pair(code: string): Promise<EngineInfo> {
    if (!this.info.baseUrl) throw new Error("engine is not running");
    const token = await pairWithCode(this.info.baseUrl, code, this.o.fetch ?? fetch);
    this.set({ token });
    return this.current;
  }

  private kill(child: ChildLike, signal: NodeJS.Signals): void {
    if (this.o.killTree) return this.o.killTree(child, signal);
    if (process.platform === "win32" && child.pid && !this.o.spawn) {
      // Signals only end the direct child on Windows; the engine's AI worker and llama-server must go too.
      nodeSpawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true }).on("error", () => child.kill());
      return;
    }
    child.kill(signal);
  }

  private launch(): void {
    const gen = ++this.generation;
    const env = this.o.env ?? process.env;
    const b = this.o.bundle;
    if (this.o.mode === "real" && b) {
      let stamp = "";
      try { stamp = lockStamp(b); } catch (e) { return this.crashed(gen, `engine files missing: ${(e as Error).message}`); }
      let synced = false;
      try { synced = readFileSync(stampFile(b), "utf8").trim() === stamp; } catch { /* first start */ }
      if (!synced) {
        mkdirSync(b.dataDir, { recursive: true });
        return this.prepare(gen, syncCommand(b, env), () => {
          try { writeFileSync(stampFile(b), stamp); } catch { /* re-checks next start */ }
          this.run(gen, bundledEngineCommand(b, env));
        });
      }
      return this.run(gen, bundledEngineCommand(b, env));
    }
    if (this.o.mode === "real" && !this.devSynced) {
      return this.prepare(gen, devSyncCommand({ repoRoot: this.o.repoRoot, env }), () => {
        this.devSynced = true;
        this.launch();
      });
    }
    this.run(gen, buildCommand(this.o.mode, { repoRoot: this.o.repoRoot, execPath: this.o.execPath ?? process.execPath, env }));
  }

  /** Build the engine's Python environment with `uv sync` (no time limit), then `then()`: installed app on first
   *  start or after an update, dev checkout on each launcher start. */
  private prepare(gen: number, c: LaunchCommand, then: () => void): void {
    this.lines = ["Setting up the engine (first start downloads Python and its libraries; this can take several minutes)..."];
    this.set({ status: "starting", error: undefined, nextRetryMs: undefined, token: undefined, baseUrl: undefined });
    let child: ChildLike;
    try {
      child = (this.o.spawn ?? (nodeSpawn as unknown as SpawnFn))(c.cmd, c.args, { cwd: c.cwd, env: c.env, stdio: ["ignore", "pipe", "pipe"] });
    } catch (e) { return this.crashed(gen, `engine setup failed: ${(e as Error).message}`); }
    this.child = child;
    for (const s of [child.stdout, child.stderr]) {
      s?.setEncoding?.("utf8");
      s?.on("data", (d: string | Buffer) => {
        for (const l of d.toString().split(/\r?\n/)) if (l.trim()) { this.lines.push(l); if (this.lines.length > 200) this.lines.shift(); }
      });
    }
    child.on("error", (e: Error) => this.crashed(gen, `engine setup failed: ${e.message}`));
    child.on("exit", (code: number | null) => {
      if (gen !== this.generation) return;
      if (code !== 0) return this.crashed(gen, `engine setup failed (uv exit ${code}); check the network connection`);
      this.child = null;
      then();
    });
  }

  private run(gen: number, c: LaunchCommand): void {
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
      if (gen === this.generation && !addressed) { this.kill(child, "SIGKILL"); this.crashed(gen, "engine did not report an address in time"); }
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
          const dir = engineRuntimeDir(env);
          try { return dir ? readFileSync(join(dir, "engine.json"), "utf8") : null; } catch { return null; }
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
          if (this.child) this.kill(this.child, "SIGKILL");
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
