import { useEffect, useState } from "react";
import { getVolume, onVolume, setVolume } from "../lib/volume";

/** App volume slider (sidebar). Click the speaker to mute / unmute. */
export function VolumeControl() {
  const [v, setV] = useState(getVolume);
  const [before, setBefore] = useState(1);
  useEffect(() => onVolume(setV), []);
  const icon = v === 0 ? "🔇" : v < 0.5 ? "🔉" : "🔊";
  return (
    <div className="volume" title={`App volume ${Math.round(v * 100)}%`}>
      <button className="icon" aria-label={v === 0 ? "Unmute" : "Mute"} onClick={() => { if (v > 0) { setBefore(v); setVolume(0); } else setVolume(before || 1); }}>{icon}</button>
      <input type="range" min={0} max={100} step={1} value={Math.round(v * 100)} aria-label="App volume" data-testid="volume"
        onChange={(e) => setVolume(Number(e.target.value) / 100)} />
    </div>
  );
}
