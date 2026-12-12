/** Settings → Compatibility: Electron launch flags for Linux (X11/XWayland, GPU compositing, VA-API) and GPU-crash hints. */
import { useEffect, useState } from "react";
import { useEngine } from "../../../lib/engine";
import type { LaunchSettings, SystemInfo } from "../../../../../shared/ipc";

export const section = { id: "compatibility", label: "Compatibility", order: 7 };

export default function Compatibility() {
  const { bridge } = useEngine();
  const [s, setS] = useState<LaunchSettings>();
  const [sys, setSys] = useState<SystemInfo>();
  const [dirty, setDirty] = useState(false);
  useEffect(() => { void bridge?.getLaunchSettings().then(setS); void bridge?.getSystemInfo().then(setSys); }, [bridge]);
  if (!s || !bridge) return null;
  const set = (p: Partial<LaunchSettings>) => { const n = { ...s, ...p }; setS(n); setDirty(true); void bridge.setLaunchSettings(n); };
  return (
    <section aria-label="Compatibility"><h2>Compatibility mode</h2>
      {sys?.gpuCrashed && <p className="error">The GPU process crashed. Try the X11 option below.</p>}
      <p>{sys?.wayland ? "Wayland session detected." : "X11 session."} Applied flags: {sys?.appliedFlags.join(" ") || "none"}</p>
      <label><input type="checkbox" checked={s.ozone === "x11"} onChange={(e) => set({ ozone: e.target.checked ? "x11" : "auto" })} /> Use X11 (XWayland)</label>
      <label><input type="checkbox" checked={s.disableGpuCompositing} onChange={(e) => set({ disableGpuCompositing: e.target.checked })} /> Disable GPU compositing</label>
      <label><input type="checkbox" checked={s.vaapi} onChange={(e) => set({ vaapi: e.target.checked })} /> VA-API video decoding (AMD/Intel)</label>
      {dirty && <button onClick={() => void bridge.relaunch()}>Restart to apply</button>}
    </section>
  );
}

