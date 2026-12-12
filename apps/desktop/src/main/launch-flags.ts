import { DEFAULT_LAUNCH_SETTINGS, type LaunchSettings } from "../shared/ipc.js";

export interface Switch { name: string; value?: string }

/** Wayland session detection (A12.3 D6). */
export function detectWayland(env: Record<string, string | undefined>): boolean {
  return env.XDG_SESSION_TYPE === "wayland" || !!env.WAYLAND_DISPLAY;
}

/** Merge persisted settings with environment opt-ins (LLA_OZONE=x11, LLA_DISABLE_GPU_COMPOSITING=1, LLA_VAAPI=1). */
export function resolveLaunchSettings(saved: Partial<LaunchSettings>, env: Record<string, string | undefined>): LaunchSettings {
  const s: LaunchSettings = { ...DEFAULT_LAUNCH_SETTINGS, ...saved };
  if (env.LLA_OZONE === "x11") s.ozone = "x11";
  if (env.LLA_DISABLE_GPU_COMPOSITING === "1") s.disableGpuCompositing = true;
  if (env.LLA_VAAPI === "1") s.vaapi = true;
  return s;
}

/** Chromium command-line switches for the given settings. Pure; the caller applies them before app.ready. */
export function computeSwitches(s: LaunchSettings, o: { platform: string; wayland: boolean }): Switch[] {
  if (o.platform !== "linux") return [];
  const out: Switch[] = [];
  if (s.ozone === "x11") out.push({ name: "ozone-platform", value: "x11" });
  else if (o.wayland) out.push({ name: "ozone-platform-hint", value: "auto" });
  if (s.disableGpuCompositing) out.push({ name: "disable-gpu-compositing" });
  if (s.vaapi) out.push({ name: "enable-features", value: "VaapiVideoDecoder,VaapiVideoEncoder,VaapiIgnoreDriverChecks" });
  return out;
}

export const formatSwitch = (s: Switch): string => (s.value === undefined ? `--${s.name}` : `--${s.name}=${s.value}`);
