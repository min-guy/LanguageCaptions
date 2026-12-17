import { describe, expect, it, vi } from "vitest";
import type { LaunchCommand } from "../../src/main/engine-launcher";
import { browserLinkStatus, ensureBrowserLink, installBrowserLink, type BrowserLinkDeps, type RunFn } from "../../src/main/native-host";
import { EXTENSION_ID } from "../../src/shared/ipc";

const ID = "b".repeat(32);
const cmd = (args: string[]): LaunchCommand => ({ cmd: "py", args: ["-m", ...args], cwd: "/", env: {} });

function deps(run: RunFn, over: Partial<BrowserLinkDeps> = {}): BrowserLinkDeps {
  return { python: cmd, run, pairingCode: () => "123456", engineUrl: () => "http://127.0.0.1:4000", ...over };
}

describe("browser link (native host)", () => {
  it("reports registrations, the pairing code and the engine address", async () => {
    const run = vi.fn<RunFn>(async () => ({ code: 0, stderr: "", stdout: `${JSON.stringify([{ browser: "brave", manifest: "/m", launcherExists: true, extensionIds: [ID] }])}\n` }));
    const st = await browserLinkStatus(deps(run));
    expect(st).toMatchObject({ available: true, pairingCode: "123456", engineUrl: "http://127.0.0.1:4000", hosts: [{ browser: "brave", extensionIds: [ID] }] });
    expect(run.mock.calls[0]![0].args).toEqual(["-m", "app.native_host", "status"]);
  });

  it("is unavailable in mock mode or before the engine is set up, but still shows the code", async () => {
    expect(await browserLinkStatus(deps(vi.fn(), { python: () => null }))).toMatchObject({ available: false, pairingCode: "123456" });
    const st = await browserLinkStatus(deps(async () => ({ code: 1, stdout: "", stderr: "No module named app\n" })));
    expect(st.available).toBe(false);
    expect(st.reason).toMatch(/No module named app/);
  });

  it("installs for the detected browsers, keeping extensions already allowed", async () => {
    const other = "c".repeat(32);
    const calls: string[][] = [];
    const run: RunFn = async (c) => {
      calls.push(c.args);
      return { code: 0, stderr: "", stdout: c.args.includes("status") ? JSON.stringify([{ browser: "brave", manifest: "/m", launcherExists: true, extensionIds: [other, "a".repeat(32)] }]) : "wrote /m\n" };
    };
    await installBrowserLink(deps(run), ` ${ID.toUpperCase()} `);
    expect(calls[1]).toEqual(["-m", "app.native_host", "install", "--browser", "detected", "--ext-id", ID, "--ext-id", other]);
    expect(calls).toHaveLength(3); // status, install, status
  });

  it("sets itself up for the extension's fixed id when the engine starts, once", async () => {
    let hosts: unknown[] = [];
    const calls: string[][] = [];
    const run: RunFn = async (c) => {
      calls.push(c.args);
      if (c.args.includes("install")) hosts = [{ browser: "brave", manifest: "/m", launcherExists: true, extensionIds: [EXTENSION_ID] }];
      return { code: 0, stderr: "", stdout: c.args.includes("status") ? JSON.stringify(hosts) : "wrote /m\n" };
    };
    expect((await ensureBrowserLink(deps(run)))?.hosts).toHaveLength(1);
    expect(calls.find((a) => a.includes("install"))).toContain(EXTENSION_ID);
    calls.length = 0;
    await ensureBrowserLink(deps(run)); // already set up: only looks
    expect(calls).toEqual([["-m", "app.native_host", "status"]]);
    expect(await ensureBrowserLink(deps(vi.fn(), { python: () => null }))).toBeNull(); // mock engine
  });

  it("rejects something that is not an extension id, and reports a failed install", async () => {
    await expect(installBrowserLink(deps(vi.fn()), "https://example.com")).rejects.toThrow(/not an extension ID/);
    const run: RunFn = async (c) => (c.args.includes("status") ? { code: 0, stdout: "[]", stderr: "" } : { code: 2, stdout: "", stderr: "boom\n" });
    await expect(installBrowserLink(deps(run), ID)).rejects.toThrow(/boom/);
  });
});
