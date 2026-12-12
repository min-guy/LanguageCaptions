import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { CorpusRecorder, replayBundle, type CorpusBundle } from "../src/corpus.js";

const DIR = join(__dirname, "../../../../fixtures/sites");
const bundles = readdirSync(DIR).filter((f) => f.endsWith(".json")).map((f) => [f, JSON.parse(readFileSync(join(DIR, f), "utf8")) as CorpusBundle] as const);

describe("site fixture bundles replay offline (6J)", () => {
  it("has at least 3 bundles", () => expect(bundles.length).toBeGreaterThanOrEqual(3));
  for (const [name, b] of bundles) {
    it(name, () => {
      const r = replayBundle(b);
      expect(r.subtitles.map((s) => s.format)).toEqual((b.expect?.subtitles ?? []).map((s) => s.format));
      if (b.expect?.renditions !== undefined) expect(r.renditions).toHaveLength(b.expect.renditions);
    });
  }
  it("recorder bounds and dedupes", () => {
    const rec = new CorpusRecorder();
    rec.add(1, { url: "a", body: "x" }); rec.add(1, { url: "a", body: "y" });
    expect(rec.bundle(1, "https://s.test/p").requests).toHaveLength(1);
    expect(rec.bundle(1, "https://s.test/p").site).toBe("s.test");
  });
});
