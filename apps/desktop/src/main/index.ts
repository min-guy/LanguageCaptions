import { app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, shell, Tray } from "electron";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { DEFAULT_LAUNCH_SETTINGS, IPC, type EngineMode, type LaunchSettings, type SystemInfo } from "../shared/ipc.js";
import { existsSync } from "node:fs";
import { EngineLauncher } from "./engine-launcher.js";
import { engineDataDir, readPairingCodeFile } from "./pairing.js";
import { browserLinkStatus, ensureBrowserLink, installBrowserLink, type BrowserLinkDeps } from "./native-host.js";
import { makeIconPng } from "./icon.js";
import { computeSwitches, detectWayland, formatSwitch, resolveLaunchSettings } from "./launch-flags.js";
import { LaunchSettingsStore } from "./settings-store.js";

const here = dirname(fileURLToPath(import.meta.url));

// ---- Launch flags (A12.3 D6). Must run before app.ready.
const store = new LaunchSettingsStore(app.getPath("userData"));
const launch: LaunchSettings = resolveLaunchSettings(store.load(), process.env);
const wayland = detectWayland(process.env);
const switches = computeSwitches(launch, { platform: process.platform, wayland });
for (const s of switches) app.commandLine.appendSwitch(s.name, s.value);
let gpuCrashed = false;

// ---- Single instance.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  void boot();
}

function engineMode(): EngineMode {
  if (process.argv.includes("--mock") || process.env.LLA_ENGINE === "mock") return "mock";
  if (process.env.LLA_ENGINE === "real") return "real";
  return launch.engineMode ?? "real";
}

async function boot(): Promise<void> {
  let win: BrowserWindow | null = null;
  let tray: Tray | null = null;
  let quitting = false;
  const repoRoot = process.env.LLA_REPO_ROOT ?? resolve(app.getAppPath(), "..", "..");
  // Installed app: engine source, uv and tools are bundled under resources/ (see electron-builder.yml).
  const bundled = app.isPackaged && !process.env.LLA_REPO_ROOT && existsSync(join(process.resourcesPath, "engine", "uv.lock"));
  const engine = new EngineLauncher({
    mode: engineMode(), repoRoot,
    ...(bundled ? { bundle: { resources: process.resourcesPath, dataDir: engineDataDir(process.env), platform: process.platform, node: process.execPath } } : {}),
  });
  engine.on("info", (info) => { win?.webContents.send(IPC.engineInfoEvent, info); tray?.setToolTip(`LLA - engine ${info.status}`); });

  const systemInfo = (): SystemInfo => ({
    platform: process.platform, wayland, electron: process.versions.electron, appVersion: app.getVersion(),
    appliedFlags: switches.map(formatSwitch), gpuCrashed,
  });

  const link: BrowserLinkDeps = {
    python: (args) => engine.pythonCommand(args),
    pairingCode: () => readPairingCodeFile(process.env),
    engineUrl: () => engine.current.baseUrl,
  };
  // Once the engine runs, register the native host for the extension (fixed id) in every browser found: the
  // extension then finds the engine and pairs by itself, nothing to paste or type.
  let linked = false;
  engine.on("info", (info) => {
    if (linked || info.status !== "running") return;
    linked = true;
    void ensureBrowserLink(link).catch((e: unknown) => { linked = false; console.warn("browser connection setup failed:", e); });
  });
  ipcMain.handle(IPC.browserLink, () => browserLinkStatus(link));
  ipcMain.handle(IPC.browserLinkInstall, (_e, id: unknown) => installBrowserLink(link, String(id)));
  ipcMain.handle(IPC.engineInfo, () => engine.current);
  ipcMain.handle(IPC.engineRestart, () => { engine.restart(); return engine.current; });
  ipcMain.handle(IPC.pair, (_e, code: unknown) => engine.pair(String(code)));
  ipcMain.handle(IPC.getLaunch, () => store.load());
  ipcMain.handle(IPC.setLaunch, (_e, s: Partial<LaunchSettings>) => store.save({ ...DEFAULT_LAUNCH_SETTINGS, ...s }));
  ipcMain.handle(IPC.system, systemInfo);
  ipcMain.handle(IPC.relaunch, () => { app.relaunch(); app.exit(0); });
  ipcMain.handle(IPC.openPaths, async (e, o: { directory?: boolean; multiple?: boolean; subtitles?: boolean } = {}) => {
    const win = BrowserWindow.fromWebContents(e.sender) ?? undefined;
    const props: ("openFile" | "openDirectory" | "multiSelections")[] = [o.directory ? "openDirectory" : "openFile"];
    if (o.multiple) props.push("multiSelections");
    const filters = o.directory ? [] : o.subtitles
      ? [{ name: "Subtitles", extensions: ["srt", "ass", "ssa", "vtt", "ttml", "lrc", "sbv"] }]
      : [{ name: "Media", extensions: ["mkv", "mp4", "m4v", "webm", "mov", "avi", "ts", "mp3", "m4a", "opus", "flac"] }, { name: "All files", extensions: ["*"] }];
    const r = win ? await dialog.showOpenDialog(win, { properties: props, filters }) : await dialog.showOpenDialog({ properties: props, filters });
    return r.canceled ? [] : r.filePaths;
  });

  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.show(); win.focus(); } });
  app.on("child-process-gone", (_e, d) => {
    if (d.type === "GPU") { gpuCrashed = true; win?.webContents.send(IPC.engineInfoEvent, engine.current); }
  });
  app.on("before-quit", () => { quitting = true; void engine.stop(); });
  app.on("window-all-closed", () => { /* stay in the tray */ });

  await app.whenReady();

  // Deny everything we do not explicitly need.
  app.on("web-contents-created", (_e, contents) => {
    contents.setWindowOpenHandler(({ url }) => { if (/^https:\/\//.test(url)) void shell.openExternal(url); return { action: "deny" }; });
    contents.on("will-navigate", (ev, url) => { if (!url.startsWith("file://") && !url.startsWith(process.env.ELECTRON_RENDERER_URL ?? "\0")) ev.preventDefault(); });
  });

  const createWindow = (): void => {
    win = new BrowserWindow({
      width: 1280, height: 820, minWidth: 900, minHeight: 600, show: false, title: "Language Learning App", autoHideMenuBar: true,
      icon: nativeImage.createFromBuffer(makeIconPng(256)),
      webPreferences: {
        preload: join(here, "../preload/index.cjs"),
        contextIsolation: true, nodeIntegration: false, sandbox: true, webSecurity: true,
      },
    });
    win.once("ready-to-show", () => win?.show());
    win.on("close", (ev) => { if (!quitting && tray) { ev.preventDefault(); win?.hide(); } });
    win.on("closed", () => { win = null; });
    if (process.env.ELECTRON_RENDERER_URL) void win.loadURL(process.env.ELECTRON_RENDERER_URL);
    else void win.loadFile(join(here, "../renderer/index.html"));
  };

  tray = new Tray(nativeImage.createFromBuffer(makeIconPng(32)));
  const show = () => { if (!win) createWindow(); else { win.show(); win.focus(); } };
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "Open", click: show },
    { label: "Restart engine", click: () => engine.restart() },
    { type: "separator" },
    { label: "Quit", click: () => { quitting = true; app.quit(); } },
  ]));
  tray.on("click", show);

  engine.start();
  createWindow();
  console.log(`[desktop] engine mode=${engineMode()} wayland=${wayland} flags=${switches.map(formatSwitch).join(" ") || "(none)"}`);
}
