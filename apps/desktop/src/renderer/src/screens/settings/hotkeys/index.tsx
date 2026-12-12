import { DEFAULT_HOTKEYS, type HotkeyAction } from "@lla/side-panel";
import { useState } from "react";
import { useSettings } from "../../../lib/settings";

export const section = { id: "hotkeys", label: "Hotkeys", order: 3 };

const LABELS: Record<HotkeyAction, string> = {
  playPause: "Play / pause", prev: "Previous line", next: "Next line", replay: "Replay line", autoPause: "Auto-pause",
  explain: "Explain line", mine: "Mine (create card)", word1: "Word: unknown", word2: "Word: learning", word3: "Word: known",
  word4: "Word: ignore", toggleTranslation: "Show/hide translation", cycleMode: "Translation mode (hide/blur/show)",
  offsetMinus: "Subtitle offset −", offsetPlus: "Subtitle offset +", study: "Study layout / fullscreen",
};

/** Invert a key→action map. */
export function byAction(map: Readonly<Record<string, string>>): Record<string, string> {
  return Object.fromEntries(Object.entries(map).map(([k, a]) => [a, k]));
}

export function keyName(k: string): string { return k === " " ? "Space" : k.toUpperCase(); }

export default function Hotkeys() {
  const { settings, user, save } = useSettings();
  const [capturing, setCapturing] = useState<HotkeyAction | null>(null);
  if (!settings) return <p>Loading…</p>;
  const map: Record<string, string> = { ...(user.hotkeys ?? DEFAULT_HOTKEYS) };
  const actions = byAction(map);
  function assign(action: HotkeyAction, key: string) {
    const k = key.length === 1 ? key.toLowerCase() : key;
    const next = Object.fromEntries(Object.entries(map).filter(([kk, a]) => a !== action && kk !== k));
    next[k] = action;
    void save({}, { hotkeys: next });
    setCapturing(null);
  }
  return (
    <section aria-label="Hotkeys">
      <h2>Hotkeys</h2>
      <table><tbody>
        {(Object.keys(LABELS) as HotkeyAction[]).map((a) => (
          <tr key={a}>
            <td>{LABELS[a]}</td>
            <td>
              <button aria-label={`Key for ${LABELS[a]}`} className={capturing === a ? "capturing" : ""}
                onClick={() => setCapturing(a)}
                onKeyDown={(e) => { if (capturing === a && !["Shift", "Control", "Alt", "Meta", "Tab"].includes(e.key)) { e.preventDefault(); if (e.key === "Escape") setCapturing(null); else assign(a, e.key); } }}>
                {capturing === a ? "Press a key…" : actions[a] !== undefined ? keyName(actions[a]!) : "—"}
              </button>
            </td>
          </tr>
        ))}
      </tbody></table>
      <button onClick={() => void save({}, { hotkeys: undefined })}>Reset to defaults</button>
    </section>
  );
}
