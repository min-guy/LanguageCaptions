/** Settings → General: theme and when untouched words count as "probably known". */
import { useSettings } from "../../../lib/settings";

export const section = { id: "general", label: "General", order: 1 };

export default function General() {
  const { settings, user, save } = useSettings();
  if (!settings) return <p>Loading…</p>;
  const g = user.general ?? {};
  return (
    <section aria-label="General">
      <h2>General</h2>
      <label>Theme{" "}
        <select value={g.theme ?? "auto"} onChange={(e) => void save({}, { general: { ...g, theme: e.target.value as "auto" } })}>
          <option value="auto">System</option><option value="light">Light</option><option value="dark">Dark</option>
        </select>
      </label>
      <label><input type="checkbox" checked={g.autoResume ?? true} onChange={(e) => void save({}, { general: { ...g, autoResume: e.target.checked } })} /> Resume episodes where I left off</label>
      <label>Mark a word "probably known" after{" "}
        <input type="number" min={0} max={100} style={{ width: 60 }} value={user.implicitKnownSightings ?? 10}
          onChange={(e) => void save({}, { implicitKnownSightings: Math.max(0, Number(e.target.value) || 0) })} />{" "}
        sightings without a lookup (0 = never)
      </label>
      <label>Downloads: use my sign-ins from{" "}
        <select aria-label="Use sign-ins from browser" value={user.downloads?.cookiesFrom ?? ""}
          onChange={(e) => void save({}, { downloads: { ...user.downloads, cookiesFrom: e.target.value as "" } })}>
          <option value="">No browser (default)</option>
          <option value="brave">Brave</option><option value="chrome">Chrome</option><option value="chromium">Chromium</option>
          <option value="edge">Edge</option><option value="firefox">Firefox</option><option value="opera">Opera</option><option value="vivaldi">Vivaldi</option>
        </select>
      </label>
      <p><small>Only needed for sites that ask you to sign in before they show a video (members-only videos, some
        social sites). The engine reads that browser's cookies when downloading; nothing is sent anywhere else.</small></p>
    </section>
  );
}
