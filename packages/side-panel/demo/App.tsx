import { useEffect, useMemo, useRef, useState } from "react";
import { EngineClient, SessionView } from "@lla/engine-client";
import type { PlayerControls } from "@lla/adapters-core";
import type { LookupResult, MediaRef, SubtitleTrack } from "@lla/shared-types";
import { SidePanel, FakeEngine, makeStressTrack } from "../src/index";

// Fixtures straight from the repo (Vite JSON imports).
const tracks = import.meta.glob("../../../fixtures/episodes/*/track.json", { eager: true, import: "default" }) as Record<string, SubtitleTrack>;
const lookups = import.meta.glob("../../../fixtures/episodes/*/lookups.json", { eager: true, import: "default" }) as Record<string, Record<string, LookupResult>>;
const medias = import.meta.glob("../../../fixtures/episodes/*/media.json", { eager: true, import: "default" }) as Record<string, MediaRef>;
const byLang = (m: Record<string, unknown>, lang: string) => m[Object.keys(m).find((k) => k.includes(`/${lang}/`))!] as never;
const LANGS = ["ja", "ko", "zh", "vi", "de", "ru"];

const MOCK_URL = "http://127.0.0.1:47100";
const MOCK_TOKEN = "mock-token-dev";

/** Fake player clock: advances in real time; feeds the SessionView like a host would (~4 Hz). */
class FakePlayer implements PlayerControls {
  time = 0; rate = 1; paused = true; private last = performance.now(); private timer: number;
  constructor(private session: SessionView, public durationMs: number) {
    this.timer = window.setInterval(() => this.tick(), 250);
  }
  private advance() { const n = performance.now(); if (!this.paused) this.time += (n - this.last) * this.rate; this.last = n; if (this.time > this.durationMs) this.time = 0; }
  private push() { this.session.updatePlayback({ sessionId: this.session.sessionId, timeMs: this.time, rate: this.rate, paused: this.paused }); }
  tick() { this.advance(); this.push(); }
  seek(sec: number) { this.advance(); this.time = sec * 1000; this.push(); }
  play() { this.advance(); this.paused = false; this.push(); }
  pause() { this.advance(); this.paused = true; this.push(); }
  setRate(r: number) { this.advance(); this.rate = r; this.push(); }
  dispose() { clearInterval(this.timer); }
}

export function App() {
  const [lang, setLang] = useState("ja");
  const [stress, setStress] = useState(false);
  const [engineKind, setEngineKind] = useState<"fake" | "mock">("fake");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [log, setLog] = useState<string[]>([]);
  const [fps, setFps] = useState(0);

  const bundle = useMemo(() => {
    const track = stress ? makeStressTrack(10000) : byLang(tracks, lang) as SubtitleTrack;
    const media: MediaRef = stress ? { mediaId: "stress", source: "generic", title: "Stress: 10,000 cues", durationMs: 10000 * 2500 } : byLang(medias, lang);
    const fake = new FakeEngine({ tracks: [track], lookups: stress ? {} : byLang(lookups, lang) });
    const engine = engineKind === "fake" ? fake.asClient() : new EngineClient({ baseUrl: MOCK_URL, token: MOCK_TOKEN });
    const session = new SessionView(engine, stress ? "stress" : `${lang}-ep1`, { host: "desktop", clientKind: "desktop" });
    if (engineKind === "mock") (engine as EngineClient).connect();
    return { fake, engine, session, media, player: new FakePlayer(session, media.durationMs ?? 60000) };
  }, [lang, stress, engineKind]);
  useEffect(() => () => { bundle.player.dispose(); bundle.session.dispose(); }, [bundle]);

  // rough fps meter
  const frames = useRef(0);
  useEffect(() => {
    let raf = 0; let t0 = performance.now();
    const loop = (t: number) => { frames.current++; if (t - t0 >= 1000) { setFps(Math.round((frames.current * 1000) / (t - t0))); frames.current = 0; t0 = t; } raf = requestAnimationFrame(loop); };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []);

  const note = (s: string) => setLog((l) => [s, ...l].slice(0, 6));
  return (
    <div style={{ display: "flex", gap: 16, height: "100%", padding: 16, boxSizing: "border-box" }}>
      <div style={{ width: 260, fontSize: 13, display: "flex", flexDirection: "column", gap: 8 }}>
        <b>SidePanel demo</b>
        <label>Language <select value={lang} onChange={(e) => { setStress(false); setLang(e.target.value); }}>{LANGS.map((l) => <option key={l}>{l}</option>)}</select></label>
        <label><input type="checkbox" checked={stress} onChange={(e) => setStress(e.target.checked)} /> Stress mode (10k cues)</label>
        <label>Engine <select value={engineKind} onChange={(e) => setEngineKind(e.target.value as "fake" | "mock")}><option value="fake">in-memory fake</option><option value="mock">mock engine ({MOCK_URL})</option></select></label>
        <label>Theme <select value={theme} onChange={(e) => setTheme(e.target.value as "light" | "dark")}><option>light</option><option>dark</option></select></label>
        <div>Page fps: <b data-testid="fps">{fps}</b></div>
        <button onClick={() => bundle.player.seek(stress ? 4000 * 2.5 : 0)}>Jump {stress ? "to cue 4000" : "to start"}</button>
        <button onClick={() => { bundle.player.rate = 8; bundle.player.play(); }}>Play at 8x (stress scroll)</button>
        <div style={{ color: "#555" }}>{log.map((l, i) => <div key={i}>{l}</div>)}</div>
      </div>
      <div style={{ height: "100%", maxHeight: 760 }}>
        <SidePanel
          key={`${lang}-${stress}-${engineKind}`}
          session={bundle.session}
          engine={bundle.engine}
          host="desktop"
          controls={bundle.player}
          media={bundle.media}
          theme={theme}
          onThisIsTheVideo={() => note("This is the video")}
          onStartWhisper={() => note("Start Whisper")}
          onStartOcr={() => note("Start OCR")}
        />
      </div>
    </div>
  );
}
