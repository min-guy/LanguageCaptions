import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { EngineLauncher, backoffDelay, buildCommand, bundleEnv, bundledEngineCommand, parseBaseUrl, syncCommand, type ChildLike, type SpawnFn } from "../../src/main/engine-launcher";
import { computeSwitches, detectWayland, resolveLaunchSettings } from "../../src/main/launch-flags";
import { makeIconPng } from "../../src/main/icon";
import { engineDataDir, engineRuntimeDir, pairingCodePath, realPairing } from "../../src/main/pairing";

class FakeChild extends EventEmitter implements ChildLike {
  pid = 123; stdout = new PassThrough(); stderr = new PassThrough();
  kill = vi.fn(() => { return true; });
}

describe("command + parsing", () => {
  it("builds real and mock commands", () => {
    const real = buildCommand("real", { repoRoot: "/r", execPath: "/e", env: {} });
    expect(real.cmd).toBe("uv");
    expect(real.args).toEqual(["run", "--project", join("/r", "engine"), "python", "-m", "app.main", "--port", "auto"]);
    const built = buildCommand("mock", { repoRoot: "/r", execPath: "/e", env: {}, exists: () => true });
    expect(built.args[0]).toBe(join("/r", "tools", "mock-engine", "dist", "cli.js"));
    expect(built.env.ELECTRON_RUN_AS_NODE).toBe("1");
    expect(buildCommand("mock", { repoRoot: "/r", execPath: "/e", env: {}, exists: () => false }).args).toContain("tsx");
  });
  it("parses addresses", () => {
    expect(parseBaseUrl('{"host":"127.0.0.1","port":4242,"pid":1}')).toBe("http://127.0.0.1:4242");
    expect(parseBaseUrl("[mock-engine] listening on http://127.0.0.1:5000/api/v1  (pair ...)")).toBe("http://127.0.0.1:5000");
    expect(parseBaseUrl("INFO started")).toBeUndefined();
  });
  it("backs off exponentially with a cap", () => {
    expect([0, 1, 2, 3].map((n) => backoffDelay(n))).toEqual([500, 1000, 2000, 4000]);
    expect(backoffDelay(20)).toBe(30000);
  });
});

describe("EngineLauncher (spawn mocked)", () => {
  let children: FakeChild[];
  let spawn: SpawnFn;
  beforeEach(() => { vi.useFakeTimers(); children = []; spawn = vi.fn(() => { const c = new FakeChild(); children.push(c); return c; }) as unknown as SpawnFn; });
  afterEach(() => vi.useRealTimers());

  const make = (mode: "mock" | "real" = "mock") => new EngineLauncher({ mode, repoRoot: "/r", spawn, env: {}, healthIntervalMs: 0, backoff: { minMs: 100, maxMs: 1000, factor: 2 } });

  it("reaches running with the mock token once the address is printed", async () => {
    const l = make(); l.start();
    expect(l.current.status).toBe("starting");
    children[0]!.stdout.write("[mock-engine] listening on http://127.0.0.1:5000/api/v1\n");
    await vi.advanceTimersByTimeAsync(0);
    expect(l.current).toMatchObject({ status: "running", baseUrl: "http://127.0.0.1:5000", token: "mock-token-dev" });
  });

  it("restarts with growing backoff after crashes, and stops cleanly", async () => {
    const l = make(); l.start();
    children[0]!.emit("exit", 1, null);
    expect(l.current).toMatchObject({ status: "restarting", nextRetryMs: 100, restarts: 1 });
    await vi.advanceTimersByTimeAsync(100);
    expect(children).toHaveLength(2);
    children[1]!.emit("exit", 1, null);
    expect(l.current.nextRetryMs).toBe(200);
    await vi.advanceTimersByTimeAsync(200);
    expect(children).toHaveLength(3);
    await l.stop();
    expect(children[2]!.kill).toHaveBeenCalled();
    children[2]!.emit("exit", 0, null);
    await vi.advanceTimersByTimeAsync(5000);
    expect(children).toHaveLength(3);
    expect(l.current.status).toBe("stopped");
  });

  it("real engine: reads the JSON address and uses LLA_DEV_TOKEN", async () => {
    const l = new EngineLauncher({ mode: "real", repoRoot: "/r", spawn, env: { LLA_DEV_TOKEN: "dev" }, healthIntervalMs: 0 });
    l.start();
    children[0]!.emit("exit", 0, null); // uv sync
    children[1]!.stdout.write('{"host":"127.0.0.1","port":4321,"pid":9}\n');
    await vi.advanceTimersByTimeAsync(0);
    expect(l.current).toMatchObject({ status: "running", baseUrl: "http://127.0.0.1:4321", token: "dev" });
  });

  it("real engine (dev checkout): syncs first without the start timeout, once per launcher", async () => {
    const calls: string[][] = [];
    const spy = vi.fn((cmd: string, args: string[]) => { calls.push([cmd, ...args]); const c = new FakeChild(); children.push(c); return c; }) as unknown as SpawnFn;
    const l = new EngineLauncher({ mode: "real", repoRoot: "/r", spawn: spy, env: {}, healthIntervalMs: 0, backoff: { minMs: 100, maxMs: 1000, factor: 2 } });
    l.start();
    expect(calls[0]).toEqual(["uv", "sync", "--project", join("/r", "engine")]);
    await vi.advanceTimersByTimeAsync(10 * 60_000); // a first sync downloads GBs: never killed for slowness
    expect(children[0]!.kill).not.toHaveBeenCalled();
    expect(l.current.status).toBe("starting");
    children[0]!.emit("exit", 0, null);
    expect(calls[1]![1]).toBe("run");
    children[1]!.emit("exit", 1, null); // engine crash: restart without another sync
    await vi.advanceTimersByTimeAsync(100);
    expect(calls[2]![1]).toBe("run");
  });

  it("real engine (dev checkout): a failed sync is reported and retried", async () => {
    const l = new EngineLauncher({ mode: "real", repoRoot: "/r", spawn, env: {}, healthIntervalMs: 0, backoff: { minMs: 100, maxMs: 1000, factor: 2 } });
    l.start();
    children[0]!.emit("exit", 2, null);
    expect(l.current).toMatchObject({ status: "restarting", restarts: 1 });
    expect(l.current.error).toMatch(/engine setup failed/);
    await vi.advanceTimersByTimeAsync(100);
    expect(children).toHaveLength(2); // sync again
  });

  it("real pairing exchanges the code via POST /pair", async () => {
    const f = vi.fn(async () => new Response(JSON.stringify({ token: "T", contractVersion: 1, engineVersion: "x" })));
    const token = await realPairing.acquireToken({ baseUrl: "http://h:1", fetch: f as never, lines: () => ["Pairing code: 123456  (also in x)"], readEngineJson: () => null, env: {} });
    expect(token).toBe("T");
    expect(f).toHaveBeenCalledWith("http://h:1/api/v1/pair", expect.objectContaining({ method: "POST" }));
  });

  it("real pairing retries while the engine is still starting, but not on a wrong code", async () => {
    vi.useRealTimers();
    let n = 0;
    const f = vi.fn(async () => {
      if (n++ < 2) throw new TypeError("fetch failed");
      return new Response(JSON.stringify({ token: "T2", contractVersion: 1, engineVersion: "x" }));
    });
    const ctx = { baseUrl: "http://h:1", lines: () => [], readEngineJson: () => null, env: { LLA_PAIR_CODE: "123456" } };
    expect(await realPairing.acquireToken({ ...ctx, fetch: f as never })).toBe("T2");
    expect(f).toHaveBeenCalledTimes(3);
    const bad = vi.fn(async () => new Response("{}", { status: 403 }));
    expect(await realPairing.acquireToken({ ...ctx, fetch: bad as never })).toBeUndefined();
    expect(bad).toHaveBeenCalledTimes(1);
  });

  it("kills an engine that never reports an address", async () => {
    const l = make(); l.start();
    await vi.advanceTimersByTimeAsync(30_001);
    expect(children[0]!.kill).toHaveBeenCalledWith("SIGKILL");
    expect(l.current.status).toBe("restarting");
  });
});

describe("launch flags + icon", () => {
  it("detects Wayland and computes switches", () => {
    expect(detectWayland({ XDG_SESSION_TYPE: "wayland" })).toBe(true);
    expect(detectWayland({})).toBe(false);
    const base = resolveLaunchSettings({}, {});
    expect(computeSwitches(base, { platform: "linux", wayland: true })).toEqual([{ name: "ozone-platform-hint", value: "auto" }]);
    const s = resolveLaunchSettings({}, { LLA_OZONE: "x11", LLA_VAAPI: "1" });
    const names = computeSwitches(s, { platform: "linux", wayland: true }).map((x) => x.name);
    expect(names).toEqual(["ozone-platform", "enable-features"]);
    expect(computeSwitches(s, { platform: "darwin", wayland: false })).toEqual([]);
  });
  it("generates a valid PNG", () => {
    const png = makeIconPng(32);
    expect(png.subarray(1, 4).toString()).toBe("PNG");
  });
});

describe("installed app (bundle)", () => {
  const b = { resources: "/res", dataDir: "/data", platform: "win32" as const };
  it("builds the uv sync and engine commands with the bundled tools on PATH", () => {
    const sync = syncCommand(b, { Path: "C:/Windows" }, () => true);
    expect(sync.cmd).toBe(join("/res", "bin", "uv.exe"));
    expect(sync.args).toEqual(["sync", "--frozen", "--no-dev", "--no-editable", "--project", join("/res", "engine")]);
    expect(sync.env.Path).toBe(`${join("/res", "bin")};C:/Windows`);
    expect(sync.env.UV_PROJECT_ENVIRONMENT).toBe(join("/data", "engine-env"));
    const run = bundledEngineCommand(b, {});
    expect(run.cmd).toBe(join("/data", "engine-env", "Scripts", "python.exe"));
    expect(run.args).toEqual(["-m", "app.main", "--port", "auto"]);
    expect(bundledEngineCommand({ ...b, platform: "linux" }, {}).cmd).toBe(join("/data", "engine-env", "bin", "python"));
  });

  it("falls back to uv on PATH (or LLA_UV) when the package has no bundled uv", () => {
    const lb = { resources: "/res", dataDir: "/data", platform: "linux" as const };
    expect(syncCommand(lb, {}, () => false).cmd).toBe("uv");
    expect(syncCommand(lb, { LLA_UV: "/opt/uv" }, () => false).cmd).toBe("/opt/uv");
    expect(syncCommand(lb, {}, () => true).cmd).toBe(join("/res", "bin", "uv"));
  });

  it("puts the bundled Java runtime on PATH and in JAVA_HOME when it is shipped", () => {
    const jre = join("/res", "bin", "jre");
    const withJre = bundleEnv(b, { PATH: "x" }, (p) => p === join(jre, "bin", "java.exe"));
    expect(withJre.JAVA_HOME).toBe(jre);
    expect(withJre.PATH).toBe(`${join("/res", "bin")};${join(jre, "bin")};x`);
    expect(withJre.LLA_BUNDLE_BIN).toBe(join("/res", "bin"));
    expect(bundleEnv(b, { PATH: "x" }, () => false).JAVA_HOME).toBeUndefined();
    const node = bundleEnv({ ...b, node: "C:/app/LanguageCaptions.exe" }, {}, () => false);
    expect(node).toMatchObject({ LLA_NODE: "C:/app/LanguageCaptions.exe", ELECTRON_RUN_AS_NODE: "1" });
    expect(bundleEnv(b, {}, () => false).ELECTRON_RUN_AS_NODE).toBeUndefined();
  });

  it("Windows data/runtime dirs follow the engine", () => {
    expect(engineDataDir({ LOCALAPPDATA: "C:/U/AppData/Local" }, "win32")).toBe(join("C:/U/AppData/Local", "lla"));
    expect(engineRuntimeDir({ LOCALAPPDATA: "L" }, "win32")).toBe(join("L", "lla", "run"));
    expect(pairingCodePath({ HOME: "/h" }, "linux")).toBe(join("/h", ".local", "share", "lla", "pairing_code"));
    expect(engineRuntimeDir({ XDG_RUNTIME_DIR: "/run/user/1" }, "linux")).toBe(join("/run/user/1", "lla"));
  });

  it("syncs once per uv.lock, then runs the engine from the environment", async () => {
    vi.useFakeTimers();
    try {
      const root = mkdtempSync(join(tmpdir(), "lla-bundle-"));
      mkdirSync(join(root, "res", "engine"), { recursive: true });
      writeFileSync(join(root, "res", "engine", "uv.lock"), "lock-v1");
      mkdirSync(join(root, "res", "bin"), { recursive: true });
      writeFileSync(join(root, "res", "bin", "uv"), "");
      const bundle = { resources: join(root, "res"), dataDir: join(root, "data"), platform: "linux" as const };
      const children: FakeChild[] = [];
      const cmds: string[] = [];
      const spawn = vi.fn((cmd: string) => { cmds.push(cmd); const c = new FakeChild(); children.push(c); return c; }) as unknown as SpawnFn;
      const killTree = vi.fn();
      const make = () => new EngineLauncher({ mode: "real", repoRoot: "/r", spawn, env: { LLA_DEV_TOKEN: "t" }, healthIntervalMs: 0, bundle, killTree });
      const l = make(); l.start();
      expect(cmds[0]).toBe(join(bundle.resources, "bin", "uv"));
      mkdirSync(join(bundle.dataDir, "engine-env"), { recursive: true });
      children[0]!.emit("exit", 0, null);
      expect(cmds[1]).toBe(join(bundle.dataDir, "engine-env", "bin", "python"));
      expect(readFileSync(join(bundle.dataDir, "engine-env", ".lla-lock-stamp"), "utf8")).toHaveLength(64);
      children[1]!.stdout.write('{"host":"127.0.0.1","port":1,"pid":2}\n');
      await vi.advanceTimersByTimeAsync(0);
      expect(l.current.status).toBe("running");
      await l.stop();
      expect(killTree).toHaveBeenCalled();
      make().start(); // same lock: no second sync
      expect(cmds[2]).toBe(join(bundle.dataDir, "engine-env", "bin", "python"));
    } finally { vi.useRealTimers(); }
  });
});
