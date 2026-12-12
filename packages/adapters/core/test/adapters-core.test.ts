import { describe, expect, it } from "vitest";
import {
  EchoOffscreenModule,
  EchoPlayerControls,
  EchoSiteAdapter,
  Html5EchoPlayerAdapter,
  collectModules,
  collectOffscreenModules,
  nameFromPath,
} from "../src/index";

describe("PlayerControls", () => {
  it("records calls", () => {
    const c = new EchoPlayerControls();
    c.seek(5);
    c.play();
    c.pause();
    c.setRate(1.5);
    expect(c.calls).toEqual([
      { method: "seek", args: [5] },
      { method: "play", args: [] },
      { method: "pause", args: [] },
      { method: "setRate", args: [1.5] },
    ]);
  });
});

describe("PlayerAdapter", () => {
  it("detects the first video and controls it", () => {
    document.body.innerHTML = `<div><video id="a"></video><video id="b"></video></div>`;
    const p = new Html5EchoPlayerAdapter();
    const v = p.detect(document);
    expect(v?.id).toBe("a");
    p.controls.seek(12);
    p.controls.setRate(2);
    expect(v?.currentTime).toBe(12);
    expect(v?.playbackRate).toBe(2);
    p.hideNativeSubtitles();
    expect(p.hidden).toBe(true);
  });
  it("returns null with no video", async () => {
    document.body.innerHTML = "";
    const p = new Html5EchoPlayerAdapter();
    expect(p.detect(document)).toBeNull();
    expect(await p.tracks()).toEqual([]);
  });
});

describe("SiteAdapter", () => {
  it("matches host and gives layout", () => {
    const s = new EchoSiteAdapter("example.test", { title: "Ep 1" });
    expect(s.matches(new URL("https://example.test/watch"))).toBe(true);
    expect(s.matches(new URL("https://other.test/"))).toBe(false);
    expect(s.media().title).toBe("Ep 1");
    expect(s.studyLayout().playerContainer).toBe("#player");
  });
});

describe("OffscreenModule", () => {
  it("runs the lifecycle", async () => {
    const m = new EchoOffscreenModule();
    await m.onStart(null);
    expect(m.running).toBe(true);
    expect(await m.onMessage({ a: 1 })).toEqual({ a: 1 });
    await m.onStop();
    expect(m.running).toBe(false);
  });
});

describe("discovery", () => {
  it("sorts by path and names modules", () => {
    const glob = { "./m/b/index.ts": 2, "./m/a/index.ts": 1 };
    const mods = collectModules(glob);
    expect(mods.map((m) => m.name)).toEqual(["a", "b"]);
    expect(nameFromPath("./screens/home.tsx")).toBe("home");
  });
  it("collects offscreen modules by id and rejects duplicates", () => {
    const z = new EchoOffscreenModule();
    const out = collectOffscreenModules<EchoOffscreenModule>({
      "./x/index.ts": { default: z },
    });
    expect(out).toEqual([z]);
    expect(() =>
      collectOffscreenModules({ "./a.ts": { default: z }, "./b.ts": { default: z } }),
    ).toThrow(/duplicate/);
  });
});
