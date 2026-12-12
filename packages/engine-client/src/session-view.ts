import type { Cue, PlaybackState, SubtitleTrack, WordState } from "@lla/shared-types";
import type { EngineClient, Unsubscribe } from "./client.js";

/**
 * Index of the cue active at `timeMs` in `cues` (sorted by startMs), or -1.
 * Binary search for the last cue starting at or before t, then walk back over overlapping cues.
 */
export function findActiveCueIndex(cues: readonly Pick<Cue, "startMs" | "endMs">[], timeMs: number): number {
  let lo = 0, hi = cues.length - 1, idx = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (cues[mid]!.startMs <= timeMs) { idx = mid; lo = mid + 1; } else hi = mid - 1;
  }
  for (let i = idx, n = 0; i >= 0 && n < 8; i--, n++) if (timeMs < cues[i]!.endMs) return i;
  return -1;
}

export interface SessionViewOptions {
  /** Monotonic ms clock. Default performance.now(). */
  now?: () => number;
  host?: "chrome" | "inpage" | "desktop";
  clientKind?: "extension" | "desktop" | "other";
}

export interface SessionSnapshot {
  sessionId: string;
  tracks: readonly SubtitleTrack[];
  vocabStates: Readonly<Record<string, WordState>>;
  playback: PlaybackState | null;
  offsetMs: number;
}

/**
 * Per-session store consumed by <SidePanel/>. Subscribes to engine events, keeps tracks (live cue updates merged
 * in), and computes the active cue from interpolated playback time. `subscribe`/`getSnapshot` follow the
 * useSyncExternalStore contract; the snapshot object changes identity only when tracks/vocab/playback/offset change.
 */
export class SessionView {
  readonly sessionId: string;
  private readonly now: () => number;
  private _tracks: SubtitleTrack[] = [];
  private _vocab: Record<string, WordState> = {};
  private base: { state: PlaybackState; at: number } | null = null;
  private _offsetMs = 0;
  private listeners = new Set<() => void>();
  private offs: Unsubscribe[] = [];
  private snap: SessionSnapshot;

  constructor(readonly engine: EngineClient | null, sessionId: string, o: SessionViewOptions = {}) {
    this.sessionId = sessionId;
    this.now = o.now ?? (() => performance.now());
    this.snap = this.makeSnap();
    if (engine) {
      this.offs.push(
        engine.on("session.tracks", (p) => { if (p.sessionId === sessionId) this.setTracks(p.tracks); }),
        engine.on("session.cueUpdate", (p) => { if (p.sessionId === sessionId) this.applyCueUpdate(p.trackId, p.cues); }),
        engine.on("vocab.changed", (p) => this.applyVocab(p.states ?? {})),
      );
      engine.attach(sessionId, { ...(o.host ? { host: o.host } : {}), ...(o.clientKind ? { clientKind: o.clientKind } : {}) });
    }
  }

  dispose(): void {
    for (const o of this.offs) o();
    this.offs = [];
    this.engine?.detach(this.sessionId);
    this.listeners.clear();
  }

  // --- external-store API
  subscribe = (fn: () => void): Unsubscribe => { this.listeners.add(fn); return () => this.listeners.delete(fn); };
  getSnapshot = (): SessionSnapshot => this.snap;
  private makeSnap(): SessionSnapshot {
    return { sessionId: this.sessionId, tracks: this._tracks, vocabStates: this._vocab, playback: this.base?.state ?? null, offsetMs: this._offsetMs };
  }
  private changed() { this.snap = this.makeSnap(); for (const l of [...this.listeners]) l(); }

  get tracks(): readonly SubtitleTrack[] { return this._tracks; }
  track(id: string): SubtitleTrack | undefined { return this._tracks.find((t) => t.id === id); }

  // --- playback
  /** Feed a PlaybackState from the host player (also forward it to the engine yourself or use `report`). */
  updatePlayback(state: PlaybackState): void {
    this.base = { state, at: this.now() };
    this.changed();
  }
  /** updatePlayback + send over the WebSocket (~4 Hz from the host). */
  report(state: PlaybackState): void { this.updatePlayback(state); this.engine?.sendPlayback(state); }

  /** Subtitle display offset (ms, positive = subtitles appear later, i.e. media time is shifted back). */
  setOffset(ms: number): void { this._offsetMs = ms; this.changed(); }
  get offsetMs(): number { return this._offsetMs; }

  /** Interpolated media time in ms (rate-aware, frozen while paused), minus the subtitle offset. 0 before any update. */
  currentTimeMs(at: number = this.now()): number {
    const b = this.base;
    if (!b) return 0;
    const dt = b.state.paused ? 0 : Math.max(0, at - b.at) * b.state.rate;
    return b.state.timeMs + dt - this._offsetMs;
  }

  activeCueIndex(trackId?: string, at?: number): number {
    const t = this.pick(trackId);
    return t?.cues ? findActiveCueIndex(t.cues, this.currentTimeMs(at)) : -1;
  }
  activeCue(trackId?: string, at?: number): Cue | null {
    const t = this.pick(trackId);
    const i = this.activeCueIndex(trackId, at);
    return t?.cues && i >= 0 ? t.cues[i]! : null;
  }
  private pick(trackId?: string): SubtitleTrack | undefined { return trackId ? this.track(trackId) : this._tracks[0]; }

  // --- event application
  private setTracks(tracks: SubtitleTrack[]) {
    this._tracks = tracks.map((t) => (t.cues ? { ...t, cues: [...t.cues].sort((a, b) => a.startMs - b.startMs) } : t));
    this.changed();
  }
  private applyCueUpdate(trackId: string, cues: Cue[]) {
    let t = this._tracks.find((x) => x.id === trackId);
    const fresh = !t;
    if (!t) t = { id: trackId, lang: "und", kind: "whisper", cues: [] };
    const byId = new Map((t.cues ?? []).map((c) => [c.id, c] as const));
    for (const c of cues) byId.set(c.id, c);
    const merged = { ...t, cues: [...byId.values()].sort((a, b) => a.startMs - b.startMs) };
    this._tracks = fresh ? [...this._tracks, merged] : this._tracks.map((x) => (x.id === trackId ? merged : x));
    this.changed();
  }
  private applyVocab(states: Record<string, WordState>) {
    this._vocab = { ...this._vocab, ...states };
    this.changed();
  }
}
