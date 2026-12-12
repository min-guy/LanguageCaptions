import type { Lang, ModelInfo, Settings } from "@lla/shared-types";
import { useEffect, useState } from "react";
import { ModelList } from "../../components/ModelList";
import { useEngine, useJobs, useLoad } from "../../lib/engine";
import type { LaunchSettings, SystemInfo } from "../../../../shared/ipc";

export const route = { label: "Settings", order: 6 };
const LANGS: Lang[] = ["ja", "ko", "zh", "vi", "de", "ru", "en"];

export function ModelsSection() {
  const { client } = useEngine();
  const jobs = useJobs(client);
  const { data, reload, error } = useLoad((c) => c.models());
  const [busy, setBusy] = useState(new Set<string>());
  useEffect(() => client?.on("models.changed", () => reload()), [client]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>Loading models...</p>;
  const running = Object.values(jobs).filter((j) => j.kind === "model_download" && j.status !== "done").map((j) => j.progress);
  return (
    <>
      <p>Hardware profile: <b>{data.hardware.profile}</b> {running.length > 0 && <span>downloading... {Math.round(100 * running.reduce((a, b) => a + b, 0) / running.length)}%</span>}</p>
      <ModelList models={data.models} hardware={data.hardware} busy={busy}
        onSelect={(m: ModelInfo) => void client?.selectModel(m.entry.id, { role: m.entry.kind as "asr" }).then(reload)}
        onDownload={(m: ModelInfo) => { setBusy((s) => new Set(s).add(m.entry.id)); void client?.downloadModel(m.entry.id); }} />
    </>
  );
}

function Languages() {
  const { client } = useEngine();
  const { data, reload } = useLoad((c) => c.getSettings());
  const save = (patch: Partial<Settings>) => data && client && void client.putSettings({ ...data, ...patch }).then(reload);
  if (!data) return null;
  return (
    <section aria-label="Languages"><h2>Languages</h2>
      <label>Help language <select value={data.helpLang ?? "en"} onChange={(e) => save({ helpLang: e.target.value as Lang })}>{LANGS.map((l) => <option key={l}>{l}</option>)}</select></label>
      <fieldset><legend>Target languages</legend>{LANGS.map((l) => (
        <label key={l}><input type="checkbox" checked={data.targetLangs?.includes(l) ?? false} onChange={(e) => save({ targetLangs: e.target.checked ? [...(data.targetLangs ?? []), l] : (data.targetLangs ?? []).filter((x) => x !== l) })} />{l}</label>
      ))}</fieldset>
    </section>
  );
}

function Offline() {
  const { client } = useEngine();
  const { data, reload } = useLoad((c) => c.offlineStatus());
  const { data: settings } = useLoad((c) => c.getSettings());
  if (!data) return null;
  return (
    <section aria-label="Offline mode"><h2>Offline mode</h2>
      <label><input type="checkbox" checked={settings?.offlineMode ?? data.offlineMode} onChange={(e) => settings && client && void client.putSettings({ ...settings, offlineMode: e.target.checked }).then(reload)} /> Never use the network</label>
      <ul>{data.features.map((f) => <li key={f.feature}>{f.feature}: {f.available ? "ready" : `needs ${f.missingAssets?.join(", ") ?? "assets"}`}</li>)}</ul>
      <button onClick={() => void client?.downloadAllAssets().then(reload)}>Download everything for offline use</button>
    </section>
  );
}

function Compatibility() {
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

const Placeholder = ({ title, children }: { title: string; children: string }) => <section aria-label={title}><h2>{title}</h2><p>{children}</p></section>;

export default function SettingsScreen() {
  return (
    <div>
      <h1>Settings</h1>
      <Languages />
      <section aria-label="Models"><h2>Models</h2><ModelsSection /></section>
      <Placeholder title="Hotkeys">Space play/pause, A/D previous/next line, S replay (customisation coming with the player).</Placeholder>
      <Placeholder title="Panel">Side panel layout and listening modes (coming with the player).</Placeholder>
      <Placeholder title="Sites">Supported streaming sites and per-site overrides (coming with the extension).</Placeholder>
      <Offline />
      <Compatibility />
    </div>
  );
}
