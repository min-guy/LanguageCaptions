import { describe, expect, it } from "vitest";
import { addRanges, bestLevel, CAPTURE_CHANNEL, createRecorder, firstGap, hasFragment, nextStep, pageSubtitles, parseCaptureOut, PENDING_MS, savable, subtitleLang, trackFor, type CaptureOut } from "../src/download/capture.js";

/** A page with a MediaSource, as the MAIN-world hook sees it. */
function page() {
  class SourceBuffer { appended: number[] = []; appendBuffer(d: BufferSource) { this.appended.push((d as ArrayBuffer).byteLength ?? 0); } }
  class MediaSource { addSourceBuffer(_mime: string) { return new SourceBuffer(); } }
  const posted: CaptureOut[] = [];
  const listeners: ((ev: MessageEvent) => void)[] = [];
  const timers: (() => void)[] = [];
  const win = {
    MediaSource, SourceBuffer,
    postMessage: (data: unknown) => { posted.push(data as CaptureOut); },
    addEventListener: (_t: string, fn: (ev: MessageEvent) => void) => { listeners.push(fn); },
    setTimeout: (fn: () => void, ms: number) => { expect(ms).toBe(PENDING_MS); timers.push(fn); return 0; },
  };
  createRecorder(win as never);
  const cmd = (type: "arm" | "release") => listeners.forEach((f) => f({ source: win, data: { channel: CAPTURE_CHANNEL, dir: "cmd", type } } as never));
  const chunks = () => posted.filter((p) => p.type === "chunk") as Extract<CaptureOut, { type: "chunk" }>[];
  return { win, MediaSource, posted, cmd, chunks, expire: () => timers.forEach((t) => t()) };
}

describe("MSE recorder (MAIN world)", () => {
  it("keeps what the player appends until armed, then hands it all over and keeps doing so", () => {
    const p = page();
    const ms = new p.MediaSource();
    const v = ms.addSourceBuffer("video/mp4; codecs=avc1");
    const a = ms.addSourceBuffer("audio/mp4; codecs=mp4a.40.2");
    expect(p.posted.at(-1)).toMatchObject({ type: "mse", buffers: [{ sb: 0, mime: "video/mp4; codecs=avc1" }, { sb: 1, mime: "audio/mp4; codecs=mp4a.40.2" }] });
    v.appendBuffer(new Uint8Array([1, 2, 3]));
    a.appendBuffer(new Uint8Array([9, 8, 7, 6]).subarray(1, 3));
    expect(p.chunks()).toEqual([]);
    expect((v as unknown as { appended: unknown[] }).appended).toHaveLength(1); // the player still gets its data
    p.cmd("arm");
    v.appendBuffer(new Uint8Array([4, 5]).buffer);
    expect(p.chunks().map((c) => [c.sb, [...new Uint8Array(c.data)]])).toEqual([[0, [1, 2, 3]], [1, [8, 7]], [0, [4, 5]]]);
  });

  it("drops everything when released, or when nobody decides in time", () => {
    for (const end of ["release", "expire"] as const) {
      const p = page();
      const sb = new p.MediaSource().addSourceBuffer("video/mp4");
      sb.appendBuffer(new Uint8Array(4));
      if (end === "release") p.cmd("release"); else p.expire();
      sb.appendBuffer(new Uint8Array(4));
      p.cmd("arm");
      expect(p.chunks()).toEqual([]);
      if (end === "expire") expect(p.posted.at(-1)).toMatchObject({ type: "restart" }); // too late to capture
    }
  });

  it("says when the player starts over with a new MediaSource while armed", () => {
    const p = page();
    new p.MediaSource().addSourceBuffer("video/mp4");
    p.cmd("arm");
    expect(p.posted.some((m) => m.type === "restart")).toBe(false);
    new p.MediaSource().addSourceBuffer("video/mp4");
    expect(p.posted.at(-2)).toMatchObject({ type: "restart" });
  });

  it("keeps the methods looking native", () => {
    const p = page();
    expect(p.MediaSource.prototype.addSourceBuffer.name).toBe("addSourceBuffer");
  });
});

describe("capture messages and tracks", () => {
  const win = {};
  it("accepts only well-formed messages from the frame's own window", () => {
    const chunk = { channel: CAPTURE_CHANNEL, dir: "out", type: "chunk", sb: 0, mime: "video/mp4", data: new ArrayBuffer(2) };
    expect(parseCaptureOut({ source: win, data: chunk }, win)).toBeTruthy();
    expect(parseCaptureOut({ source: {}, data: chunk }, win)).toBeNull();
    expect(parseCaptureOut({ source: win, data: { ...chunk, data: "x" } }, win)).toBeNull();
    expect(parseCaptureOut({ source: win, data: { ...chunk, dir: "cmd" } }, win)).toBeNull();
    expect(parseCaptureOut({ source: win, data: { channel: CAPTURE_CHANNEL, dir: "out", type: "mse", buffers: [{ sb: "0", mime: 1 }] } }, win)).toBeNull();
  });
  it("maps SourceBuffers to the engine's video and audio tracks", () => {
    const taken = new Map<number, string>();
    expect(trackFor("audio/mp4", taken, 1)).toBe("a");
    expect(trackFor("video/mp4", taken, 0)).toBe("v");
    expect(trackFor("video/mp4", taken, 0)).toBe("v");
    expect(trackFor("video/mp4", taken, 2)).toBeNull(); // a second video buffer isn't saved
    expect(savable("video/mp4; codecs=\"avc1\"")).toBe(true);
    expect(savable("video/webm; codecs=vp9")).toBe(false);
  });
});

describe("driving the player", () => {
  it("merges what was buffered over time and finds the first gap", () => {
    const c = addRanges(addRanges([], [[0.1, 30]]), [[29.99, 60], [100, 120]]);
    expect(c).toEqual([[0.1, 60], [100, 120]]);
    expect(firstGap(c, 120)).toBe(60);
    expect(firstGap([[0.2, 119.7]], 120)).toBeNull();
  });
  it("jumps to the end of the buffer, goes back to gaps, and slows down at the end", () => {
    // playing at 10 s with 40 s buffered: skip ahead inside the buffer
    expect(nextStep({ covered: [[0, 40]], buffered: [[0, 40]], t: 10, duration: 1400 })).toEqual({ seek: 38.5, rate: 16 });
    // nothing more buffered: keep playing fast
    expect(nextStep({ covered: [[0, 40]], buffered: [[0, 40]], t: 39, duration: 1400 })).toEqual({ rate: 16 });
    expect(nextStep({ covered: [[0, 40]], buffered: [[0, 40]], t: 39, duration: Infinity })).toEqual({ rate: 1 });
    // started at 900 s (the site resumed): go back to the start
    expect(nextStep({ covered: [[900, 950]], buffered: [[900, 950]], t: 910, duration: 1400 })).toMatchObject({ seek: 0 });
    // the user seeked away from the gap at 200 s
    expect(nextStep({ covered: [[0, 200], [600, 640]], buffered: [[600, 640]], t: 620, duration: 1400 })).toMatchObject({ seek: 199.5 });
    // near the end, play at normal speed so "ended" (and the site's auto-next) isn't hit before we stop
    expect(nextStep({ covered: [[0, 1395]], buffered: [[1380, 1395]], t: 1394, duration: 1400 }).rate).toBe(1);
    expect(nextStep({ covered: [[0, 1400]], buffered: [], t: 5, duration: 1400 })).toEqual({ rate: 1, done: true });
  });
});

describe("subtitles a page lists, resume and quality", () => {
  // As reanime.cz's player (flixcloud) embeds them in its page data.
  const page = `subtitles:[{url:"https://subs.example/v/v_eng_3.ass",language:"English (ASS / Main)",format:"ass",default:true},
    {url:"https://subs.example/v/v_eng_4.ass",language:"English (ASS / Forced)",format:"ass"},
    {url:"https://subs.example/v/v_eng_5.srt",language:"English (SRT / Main)",format:"srt"},
    {url:"https://subs.example/v/v_eng_6.sup",language:"English (PGS / Main)",format:"sup"},
    {url:"https://subs.example/v/v_jpn_2.ass",language:"Japanese (ASS / Main)",format:"ass"},
    {url:"https://subs.example/v/v_por_17.ass",language:"Portuguese (ASS / Main (Brazilian))",format:"ass"},
    {url:"https://subs.example/v/v_spa_10.ass",language:"Spanish (ASS / Main)",format:"ass"},
    {url:"https://subs.example/v/v_spa_9.ass",language:"Spanish (ASS / Main (Latin American))",format:"ass"},
    {url:"https://subs.example/v/v.srt",language:"English (Dubtitle(AI))",format:"srt"}]`;
  it("keeps one main text track per language and variant", () => {
    const subs = pageSubtitles(page);
    expect(subs.map((s) => [s.lang, s.format, s.url.split("/").pop()])).toEqual([
      ["en", "srt", "v_eng_5.srt"], ["ja", "ass", "v_jpn_2.ass"], ["pt", "ass", "v_por_17.ass"],
      ["es", "ass", "v_spa_10.ass"], ["es", "ass", "v_spa_9.ass"],
    ]);
  });
  it("reads the language from the label or the file name", () => {
    expect(subtitleLang("English (SRT / Main)", "x")).toBe("en");
    expect(subtitleLang("", "https://a/b/ep1_fre_11.ass")).toBe("fre");
    expect(subtitleLang("", "https://a/b/ep1.ja.vtt")).toBe("ja");
    expect(subtitleLang("Klingon", "https://a/b/ep1.vtt")).toBe("");
  });
  it("tells fragments from init segments", () => {
    const box = (type: string, size = 16) => { const b = new Uint8Array(size); new DataView(b.buffer).setUint32(0, size); b.set([...type].map((c) => c.charCodeAt(0)), 4); return b; };
    const join = (...p: Uint8Array[]) => { const o = new Uint8Array(p.reduce((n, x) => n + x.length, 0)); let i = 0; for (const x of p) { o.set(x, i); i += x.length; } return o.buffer; };
    expect(hasFragment(join(box("ftyp"), box("moov")))).toBe(false);
    expect(hasFragment(join(box("moof"), box("mdat")))).toBe(true);
    expect(hasFragment(join(box("styp"), box("moof")))).toBe(true);
  });
  it("sends the player's time offset with each chunk", () => {
    class SB { timestampOffset = -0.083; appendBuffer() { /* player */ } }
    class MS { addSourceBuffer() { return new SB(); } }
    const posted: CaptureOut[] = [];
    const listeners: ((ev: MessageEvent) => void)[] = [];
    const win = { MediaSource: MS, SourceBuffer: SB, postMessage: (d: unknown) => posted.push(d as CaptureOut), addEventListener: (_t: string, f: (ev: MessageEvent) => void) => listeners.push(f), setTimeout: () => 0 };
    createRecorder(win as never);
    const sb = new (win.MediaSource as unknown as typeof MS)().addSourceBuffer();
    listeners.forEach((f) => f({ source: win, data: { channel: CAPTURE_CHANNEL, dir: "cmd", type: "arm" } } as never));
    (sb as unknown as SourceBuffer).appendBuffer(new Uint8Array(2));
    expect(posted.at(-1)).toMatchObject({ type: "chunk", tso: -0.083 });
  });
  it("holds a global hls.js player at its best quality once armed", () => {
    class SB { timestampOffset = 0; appendBuffer() { /* player */ } }
    class MS { addSourceBuffer() { return new SB(); } }
    const listeners: ((ev: MessageEvent) => void)[] = [];
    const win: Record<string, unknown> = { MediaSource: MS, SourceBuffer: SB, postMessage: () => 0, addEventListener: (_t: string, f: (ev: MessageEvent) => void) => listeners.push(f), setTimeout: () => 0 };
    createRecorder(win as never);
    class Hls { levels = [{ bitrate: 800e3, height: 480 }, { bitrate: 4e6, height: 1080 }]; loadLevel = -1; attachMedia() { /* player */ } }
    win.Hls = Hls; // the page's script loads hls.js after our hook
    const hls = new (win.Hls as typeof Hls)();
    hls.attachMedia();
    new (win.MediaSource as unknown as typeof MS)().addSourceBuffer();
    expect(hls.loadLevel).toBe(-1); // left alone until a capture starts
    listeners.forEach((f) => f({ source: win, data: { channel: CAPTURE_CHANNEL, dir: "cmd", type: "arm" } } as never));
    expect(hls.loadLevel).toBe(1);
    expect(bestLevel([])).toBe(-1);
  });
});
