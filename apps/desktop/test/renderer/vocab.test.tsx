import type { VocabItem } from "@lla/shared-types";
import { describe, expect, it } from "vitest";
import { filterVocab } from "../../src/renderer/src/screens/vocabulary";

const LANGS = ["ja", "ko", "zh", "vi", "de", "ru"] as const;
const STATES = ["unknown", "learning", "known", "ignored"] as const;
const rows: VocabItem[] = Array.from({ length: 50_000 }, (_, i) => ({
  lemmaId: i, lang: LANGS[i % 6]!, lemma: `word${i}`, reading: `r${i % 997}`, state: STATES[i % 4]!, seenCount: i % 50,
}));

describe("vocabulary filter (3F)", () => {
  it("filters 50k rows in < 100 ms", () => {
    const t0 = performance.now();
    const a = filterVocab(rows, { lang: "de", state: "known", q: "" });
    const b = filterVocab(rows, { lang: "all", state: "all", q: "word4999" });
    const c = filterVocab(rows, { lang: "ja", state: "all", q: "r12" });
    const dt = performance.now() - t0;
    expect(a.every((v) => v.lang === "de" && v.state === "known")).toBe(true);
    expect(b.map((v) => v.lemma)).toContain("word4999");
    expect(c.length).toBeGreaterThan(0);
    expect(dt).toBeLessThan(100);
  });
});
