/** Types shared by the main process, the preload bridge and the renderer. */

export type EngineMode = "real" | "mock";
export type EngineStatus = "stopped" | "starting" | "running" | "restarting" | "failed";

/** What the renderer needs to talk to the engine. `token` is only set once pairing succeeded. */
export interface EngineInfo {
  mode: EngineMode;
  status: EngineStatus;
  baseUrl?: string;
  token?: string;
  pid?: number;
  /** Consecutive crash count since the last healthy start. */
  restarts: number;
  /** Delay before the next restart attempt (status "restarting"). */
  nextRetryMs?: number;
  error?: string;
  /** Last lines of engine output, for the diagnostics view. */
  log?: string[];
}

/** Chromium launch settings. Applied at startup, so changing them needs a restart (Settings -> Compatibility). */
export interface LaunchSettings {
  /** "auto": Electron default (Wayland when available). "x11": force XWayland (--ozone-platform=x11). */
  ozone: "auto" | "x11";
  disableGpuCompositing: boolean;
  /** --enable-features=VaapiVideoDecoder,... (AMD/Intel only; NVIDIA has no VA-API on Linux). */
  vaapi: boolean;
  /** Force an engine mode instead of env/default. */
  engineMode?: EngineMode;
}

export const DEFAULT_LAUNCH_SETTINGS: LaunchSettings = { ozone: "auto", disableGpuCompositing: false, vaapi: false };

export interface SystemInfo {
  platform: string;
  wayland: boolean;
  electron: string;
  appVersion: string;
  /** Flags that were actually applied at startup. */
  appliedFlags: string[];
  /** Set after a GPU process crash: suggests enabling compatibility mode (A12.3 D6). */
  gpuCrashed: boolean;
}

/** API exposed on `window.lla` by the preload script. */
export interface LlaBridge {
  getEngineInfo(): Promise<EngineInfo>;
  onEngineInfo(cb: (info: EngineInfo) => void): () => void;
  restartEngine(): Promise<EngineInfo>;
  /** Exchange a pairing code (real engine) and return the updated info. */
  pair(code: string): Promise<EngineInfo>;
  getLaunchSettings(): Promise<LaunchSettings>;
  setLaunchSettings(s: LaunchSettings): Promise<LaunchSettings>;
  getSystemInfo(): Promise<SystemInfo>;
  /** Relaunch the whole app (to apply launch flags). */
  relaunch(): Promise<void>;
  /** Native open dialog: media files, or a folder when `directory` is set. Empty if cancelled. */
  openPaths(opts: { directory?: boolean; multiple?: boolean; subtitles?: boolean }): Promise<string[]>;
}

export const IPC = {
  engineInfo: "lla:engine-info",
  engineInfoEvent: "lla:engine-info-event",
  engineRestart: "lla:engine-restart",
  pair: "lla:pair",
  getLaunch: "lla:launch-get",
  setLaunch: "lla:launch-set",
  system: "lla:system",
  relaunch: "lla:relaunch",
  openPaths: "lla:open-paths",
} as const;
