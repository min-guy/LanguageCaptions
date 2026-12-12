/** Playback toolbar: previous/next line, play/pause, auto-pause, loop, rate, subtitle offset, track source. */
import type { SubtitleTrack } from "@lla/shared-types";
import { Button } from "@lla/ui-kit";

const RATES = [0.5, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 2];
const KIND_LABEL: Record<string, string> = { human: "human", auto: "auto-caption", whisper: "Whisper", mt: "MT", user_file: "file", ocr: "OCR" };

export interface ControlsBarProps {
  playing: boolean;
  rate: number;
  autoPause: boolean;
  loop?: boolean;
  offsetMs: number;
  track: SubtitleTrack | null;
  onPrev(): void;
  onNext(): void;
  onPlayPause(): void;
  onAutoPause(): void;
  onLoop?(): void;
  onRate(r: number): void;
  onOffset(deltaMs: number): void;
}

export function ControlsBar(p: ControlsBarProps) {
  const rates = RATES.includes(p.rate) ? RATES : [...RATES, p.rate].sort((a, b) => a - b);
  const src = p.track ? `${KIND_LABEL[p.track.kind] ?? p.track.kind}${p.track.label ? ` · ${p.track.label}` : ""}` : "none";
  return (
    <div className="lla-controls" role="toolbar" aria-label="Playback controls">
      <Button variant="ghost" size="sm" onClick={p.onPrev} aria-label="Previous line">◀◀</Button>
      <Button variant="ghost" size="sm" onClick={p.onPlayPause} aria-label={p.playing ? "Pause" : "Play"}>{p.playing ? "❚❚" : "▶"}</Button>
      <Button variant="ghost" size="sm" onClick={p.onNext} aria-label="Next line">▶▶</Button>
      <Button size="sm" pressed={p.autoPause} onClick={p.onAutoPause} aria-label="Auto-pause">⏸auto</Button>
      {p.onLoop && <Button size="sm" pressed={!!p.loop} onClick={p.onLoop} aria-label="Loop line">⟲loop</Button>}
      <select className="lla-rate" aria-label="Playback rate" value={p.rate} onChange={(e) => p.onRate(Number(e.target.value))}>
        {rates.map((r) => <option key={r} value={r}>{r}×</option>)}
      </select>
      <span className="lla-offset">
        <Button variant="ghost" size="sm" onClick={() => p.onOffset(-50)} aria-label="Offset minus 50 ms">−</Button>
        <span data-testid="offset" className="lla-dim">{p.offsetMs > 0 ? "+" : ""}{p.offsetMs}ms</span>
        <Button variant="ghost" size="sm" onClick={() => p.onOffset(50)} aria-label="Offset plus 50 ms">+</Button>
      </span>
      <span className="lla-src lla-dim" data-testid="source-indicator" title="Subtitle source">src: {src}</span>
    </div>
  );
}
