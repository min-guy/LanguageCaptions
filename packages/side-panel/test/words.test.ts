import { describe, expect, it } from "vitest";
import { wordRows } from "../src/tabs/words/index.js";

const tok = (lemma: string, id: number) => ({ surface: lemma, lemma, lemmaId: id, isWord: true, start: 0, end: 1 });
describe("words tab (7A)", () => {
  it("ranks unknown words by frequency and computes coverage", () => {
    const cues = [
      { id: "1", startMs: 0, endMs: 1, text: "", tokens: [tok("猫", 1), tok("犬", 2), tok("猫", 1)] },
      { id: "2", startMs: 1, endMs: 2, text: "", tokens: [tok("猫", 1), tok("家", 3), tok("犬", 2), { surface: "。", lemma: "。", isWord: false, start: 0, end: 1 }] },
    ];
    const known = new Set([2]);
    const { rows, coverage } = wordRows(cues as never, (t) => (known.has(t.lemmaId!) ? "known" : "unknown"));
    expect(rows.map((r) => `${r.lemma}${r.count}`)).toEqual(["猫3", "家1", "犬2"]);
    expect(coverage).toBeCloseTo(2 / 6);
  });
});
