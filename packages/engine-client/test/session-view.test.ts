import { describe, expect, it } from "vitest";
import type { Cue } from "@lla/shared-types";
import { SessionView, findActiveCueIndex } from "../src/index.js";

const cue = (id: string, s: number, e: number): Cue => ({ id, startMs: s, endMs: e, text: id });

describe("findActiveCueIndex", () => {
  const cues = [cue("a", 0, 1000), cue("b", 1000, 2000), cue("c", 3000, 4000)];
  it("finds cues, gaps and bounds", () => {
    expect(findActiveCueIndex(cues, 0)).toBe(0);
    expect(findActiveCueIndex(cues, 999)).toBe(0);
    expect(findActiveCueIndex(cues, 1000)).toBe(1);
    expect(findActiveCueIndex(cues, 2500)).toBe(-1);
    expect(findActiveCueIndex(cues, 3999)).toBe(2);
    expect(findActiveCueIndex(cues, 4000)).toBe(-1);
    expect(findActiveCueIndex(cues, -5)).toBe(-1);
    expect(findActiveCueIndex([], 5)).toBe(-1);
  });
  it("handles overlapping cues", () => {
    expect(findActiveCueIndex([cue("a", 0, 5000), cue("b", 1000, 1500)], 3000)).toBe(0);
  });
});

describe("SessionView interpolation", () => {
  function make() {
    let t = 1000;
    const v = new SessionView(null, "s1", { now: () => t });
    (v as any).setTracks([{ id: "t", lang: "en", kind: "human", cues: [cue("a", 0, 1000), cue("b", 1000, 2000), cue("c", 5000, 6000)] }]);
    return { v, advance: (ms: number) => (t += ms) };
  }
  it("interpolates while playing, rate-aware", () => {
    const { v, advance } = make();
    v.updatePlayback({ sessionId: "s1", timeMs: 500, rate: 2, paused: false });
    expect(v.currentTimeMs()).toBe(500);
    advance(250);
    expect(v.currentTimeMs()).toBe(1000);
    expect(v.activeCue()?.id).toBe("b");
    advance(2000);
    expect(v.currentTimeMs()).toBe(5000);
    expect(v.activeCue()?.id).toBe("c");
  });
  it("freezes when paused and applies offset", () => {
    const { v, advance } = make();
    v.updatePlayback({ sessionId: "s1", timeMs: 500, rate: 1, paused: true });
    advance(5000);
    expect(v.currentTimeMs()).toBe(500);
    v.setOffset(-600); // subtitles earlier
    expect(v.activeCue()?.id).toBe("b");
  });
  it("merges cue updates and notifies", () => {
    const { v } = make();
    let n = 0;
    v.subscribe(() => n++);
    (v as any).applyCueUpdate("t", [{ ...cue("a", 0, 1000), translation: "hi" }, cue("z", 7000, 8000)]);
    expect(n).toBe(1);
    expect(v.track("t")!.cues!.map((c) => c.id)).toEqual(["a", "b", "c", "z"]);
    expect(v.track("t")!.cues![0]!.translation).toBe("hi");
    expect(v.getSnapshot().tracks).toBe(v.tracks);
  });
});
