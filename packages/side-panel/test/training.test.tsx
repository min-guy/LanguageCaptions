import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Cue } from "@lla/shared-types";
import { CueText, phraseRanges } from "../src/CueText.js";
import { morae, Pitch, pitchLevels } from "../src/LookupDrawer.js";

describe("pitch accent", () => {
  it("splits morae and places the downstep", () => {
    expect(morae("きょう")).toEqual(["きょ", "う"]);
    expect(morae("がっこう")).toEqual(["が", "っ", "こ", "う"]);
    expect(pitchLevels(3, 0)).toEqual([false, true, true]); // heiban
    expect(pitchLevels(3, 1)).toEqual([true, false, false]); // atamadaka
    expect(pitchLevels(4, 2)).toEqual([false, true, false, false]); // nakadaka
    expect(pitchLevels(2, 2)).toEqual([false, true]); // odaka: drops on the following particle
  });
  it("draws high morae and the drop", () => {
    render(<Pitch reading="たべる" drop={2} />);
    const p = screen.getByTestId("pitch");
    expect(p.getAttribute("title")).toBe("Pitch accent [2]: nakadaka (drops inside)");
    const spans = [...p.querySelectorAll("span")].slice(0, 3);
    expect(spans.map((s) => s.className)).toEqual(["l", "h drop", "l"]);
  });
});

describe("saved phrases", () => {
  it("finds every occurrence, ignoring case", () => {
    expect(phraseRanges("Ich habe keine Ahnung, keine Ahnung!", ["keine ahnung"])).toEqual([[9, 21], [23, 35]]);
    expect(phraseRanges("abc", undefined)).toEqual([]);
  });
  it("marks the words a phrase covers", () => {
    const cue: Cue = { id: "c", startMs: 0, endMs: 1, text: "keine Ahnung hier", tokens: [
      { surface: "keine", lemma: "kein", pos: "det", start: 0, end: 5, isWord: true },
      { surface: "Ahnung", lemma: "Ahnung", pos: "noun", start: 6, end: 12, isWord: true },
      { surface: "hier", lemma: "hier", pos: "adv", start: 13, end: 17, isWord: true },
    ] };
    const { container } = render(<CueText cue={cue} lang="de" phrases={["Keine Ahnung"]} readings="off" />);
    const marked = [...container.querySelectorAll('[data-phrase="true"]')].map((e) => e.textContent);
    expect(marked).toEqual(["keine", "Ahnung"]);
  });
});

describe("readings when pointing at a word", () => {
  it("renders every reading, hidden until the word is hovered or focused", () => {
    const cue: Cue = { id: "k", startMs: 0, endMs: 1, text: "그럴 리가요", tokens: [
      { surface: "그럴", lemma: "그렇다", pos: "adj", reading: "geureol", start: 0, end: 2, isWord: true, state: "known" },
      { surface: "리가요", lemma: "리", pos: "noun", reading: "rigayo", start: 3, end: 6, isWord: true, state: "unknown" },
    ] };
    const { container } = render(<CueText cue={cue} lang="ko" readings="hover" />);
    expect(container.querySelector(".lla-cue-text")?.getAttribute("data-readings")).toBe("hover");
    expect([...container.querySelectorAll("rt")].map((r) => r.textContent)).toEqual(["geureol", "rigayo"]);
  });
});
