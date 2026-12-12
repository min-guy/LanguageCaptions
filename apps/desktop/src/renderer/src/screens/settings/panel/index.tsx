/** Settings → Panel: side-panel defaults (font size, width, translation, upcoming lines). */
import { DEFAULT_SETTINGS, type PanelSettings } from "@lla/side-panel";
import { useSettings } from "../../../lib/settings";

export const section = { id: "panel", label: "Panel", order: 4 };

export default function Panel() {
  const { settings, user, save } = useSettings();
  if (!settings) return <p>Loading…</p>;
  const p: PanelSettings = { ...DEFAULT_SETTINGS, ...(user.panel as Partial<PanelSettings> | undefined) };
  const set = (patch: Partial<PanelSettings>) => void save({}, { panel: { ...p, ...patch } });
  return (
    <section aria-label="Panel">
      <h2>Panel</h2>
      <label>Font size <input type="range" min={0.7} max={2} step={0.05} value={p.fontScale} onChange={(e) => set({ fontScale: Number(e.target.value) })} /> {Math.round(p.fontScale * 100)}%</label>
      <label>Width <input type="range" min={300} max={720} step={10} value={p.width} onChange={(e) => set({ width: Number(e.target.value) })} /> {p.width}px</label>
      <label>Translation{" "}
        <select value={p.mode} onChange={(e) => set({ mode: e.target.value })}>
          <option value="show">Show</option><option value="blur">Blur until hover</option><option value="hide">Hidden until revealed</option>
        </select>
      </label>
      <label><input type="checkbox" checked={p.translation} onChange={(e) => set({ translation: e.target.checked })} /> Show translations</label>
      <label>Upcoming lines{" "}
        <select value={p.upcoming} onChange={(e) => set({ upcoming: e.target.value as "show" | "hide" })}><option value="show">Show</option><option value="hide">Hide</option></select>
      </label>
      <label><input type="checkbox" checked={p.autoPause} onChange={(e) => set({ autoPause: e.target.checked })} /> Auto-pause after each line</label>
      <label><input type="checkbox" checked={p.pauseOnHover} onChange={(e) => set({ pauseOnHover: e.target.checked })} /> Pause while hovering the panel</label>
    </section>
  );
}
