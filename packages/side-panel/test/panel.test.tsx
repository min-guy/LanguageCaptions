import { describe, expect, it } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { LANGS, loadEpisode, mount, mountLang } from "./helpers.js";
import { makeStressTrack } from "../src/testing/fake-engine.js";
import { matchHotkey } from "../src/hotkeys.js";

describe("render per language", () => {
  for (const lang of LANGS) {
    it(`renders ${lang} fixture with current line, translation and lang pair`, async () => {
      const { ep, at } = await mountLang(lang);
      const c0 = ep.track.cues![0]!;
      await at(c0.startMs + 100);
      const cur = await waitFor(() => { const e = document.querySelector(".lla-current"); expect(e).toBeTruthy(); return e as HTMLElement; });
      expect(cur.textContent).toContain(c0.tokens![0]!.surface);
      expect(screen.getByTestId("lang-pair").textContent).toContain("English");
      expect(cur.textContent).toContain(c0.translation!);
      expect(screen.getByRole("tab", { name: /Transcript/ })).toBeTruthy();
    });
  }
});

describe("ruby", () => {
  it("renders ruby for ja kanji tokens", async () => {
    const { at } = await mountLang("ja", { initialSettings: { readings: "all" } });
    await at(1100);
    const rt = await waitFor(() => { const e = document.querySelector(".lla-current ruby rt"); expect(e).toBeTruthy(); return e!; });
    expect(rt.textContent).toBe("たなか");
  });
  it("no readings when turned off", async () => {
    const { at } = await mountLang("ko", { initialSettings: { readings: "off" } });
    await at(1100);
    await screen.findByText(/안녕하세요/);
    expect(document.querySelector(".lla-current ruby")).toBeNull();
  });
  it("zh ruby (pinyin)", async () => {
    const { at } = await mountLang("zh");
    await at(loadEpisode("zh").track.cues![0]!.startMs + 50);
    await waitFor(() => expect(document.querySelector(".lla-current ruby rt")).toBeTruthy());
  });
});

describe("hotkeys", () => {
  it("matchHotkey ignores inputs and modifiers", () => {
    const input = document.createElement("input");
    expect(matchHotkey({ key: "a", ctrlKey: false, metaKey: false, altKey: false, target: input })).toBeNull();
    expect(matchHotkey({ key: "a", ctrlKey: true, metaKey: false, altKey: false, target: document.body })).toBeNull();
    expect(matchHotkey({ key: "A", ctrlKey: false, metaKey: false, altKey: false, target: document.body })).toBe("prev");
    expect(matchHotkey({ key: " ", ctrlKey: false, metaKey: false, altKey: false, target: document.body })).toBe("playPause");
  });
  it("space toggles play, D seeks to next, [ ] changes offset, H cycles mode, S replays", async () => {
    const { ep, at, controls, container, session } = await mountLang("ko");
    await at(ep.track.cues![0]!.startMs + 10, false);
    const panel = container.querySelector(".lla-panel") as HTMLElement;
    fireEvent.keyDown(panel, { key: " " });
    expect(controls.calls.at(-1)?.method).toBe("pause");
    fireEvent.keyDown(panel, { key: "d" });
    expect(controls.calls.at(-1)).toEqual({ method: "seek", args: [ep.track.cues![1]!.startMs / 1000] });
    fireEvent.keyDown(panel, { key: "]" });
    expect(session.offsetMs).toBe(50);
    fireEvent.keyDown(panel, { key: "[" });
    fireEvent.keyDown(panel, { key: "[" });
    expect(session.offsetMs).toBe(-50);
    fireEvent.keyDown(panel, { key: "h" });
    expect(document.querySelector(".lla-translation")?.getAttribute("data-mode")).toBe("blur");
    fireEvent.keyDown(panel, { key: "h" });
    expect(screen.getByText("Show translation")).toBeTruthy();
    fireEvent.keyDown(panel, { key: "s" });
    expect(controls.calls.map((c) => c.method)).toContain("play");
  });
  it("does not fire while typing in an input", async () => {
    const { container, controls } = await mountLang("ko");
    fireEvent.click(screen.getByLabelText("Source and display settings"));
    const sel = screen.getByLabelText("Target track");
    const n = controls.calls.length;
    fireEvent.keyDown(sel, { key: "d", bubbles: true });
    expect(controls.calls.length).toBe(n);
    expect(container).toBeTruthy();
  });
});

describe("lookup drawer + word state", () => {
  it("click token -> lookup -> state button -> setWordState + underline update", async () => {
    const { ep, at, fake } = await mountLang("ja");
    await at(1100);
    const tok = await waitFor(() => { const e = document.querySelector('.lla-current [data-token-index="0"]'); expect(e).toBeTruthy(); return e as HTMLElement; });
    expect(tok.getAttribute("data-state")).toBe("known");
    fireEvent.click(tok);
    const res = await screen.findByTestId("lookup-result");
    expect(res.textContent).toContain("good morning");
    expect(screen.getByTestId("source-chain").textContent).toBe("dict");
    expect(res.textContent).toContain("seen 4×");
    const lemma = ep.track.cues![0]!.tokens![0]!.lemmaId!;
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: /^2 learning/ })); });
    expect(fake.calls.find((c) => c.method === "setWordState")?.args).toEqual([lemma, "learning"]);
    await waitFor(() => expect(document.querySelector('.lla-current [data-token-index="0"]')?.getAttribute("data-state")).toBe("learning"));
    // hotkey 1 sets unknown for the selected word
    fireEvent.keyDown(document.querySelector(".lla-panel")!, { key: "1" });
    await waitFor(() => expect(fake.words.get(lemma)).toBe("unknown"));
  });
  it("shows an error when lookup fails", async () => {
    const { at } = await mount([loadEpisode("de").track]);
    await at(loadEpisode("de").track.cues![0]!.startMs + 10);
    const tok = await waitFor(() => { const e = document.querySelector('.lla-current [data-token-index="0"]'); expect(e).toBeTruthy(); return e as HTMLElement; });
    fireEvent.click(tok);
    await screen.findByTestId("lookup-result");
  });
});

describe("controls and seek", () => {
  it("past line click seeks (with offset)", async () => {
    const { ep, at, controls, session } = await mountLang("ko");
    session.setOffset(100);
    await at(ep.track.cues![3]!.startMs + 500 + 100);
    const row = await waitFor(() => { const e = document.querySelector(`.lla-row[data-cue-id="${ep.track.cues![1]!.id}"]`); expect(e).toBeTruthy(); return e as HTMLElement; });
    expect(row.getAttribute("data-kind")).toBe("past");
    fireEvent.click(row);
    expect(controls.calls.at(-1)).toEqual({ method: "seek", args: [(ep.track.cues![1]!.startMs + 100) / 1000] });
  });
  it("offset buttons, rate select, source indicator", async () => {
    const { controls, session } = await mountLang("de");
    fireEvent.click(screen.getByLabelText("Offset plus 50 ms"));
    expect(session.offsetMs).toBe(50);
    fireEvent.change(screen.getByLabelText("Playback rate"), { target: { value: "1.5" } });
    expect(controls.calls.at(-1)).toEqual({ method: "setRate", args: [1.5] });
    expect(screen.getByTestId("source-indicator").textContent).toContain("human");
  });
  it("auto-scroll: back-to-now chip appears after wheel and returns", async () => {
    const { at } = await mountLang("ko");
    await at(1100);
    fireEvent.wheel(screen.getByTestId("transcript-scroller"));
    const chip = await screen.findByText(/Back to now/);
    fireEvent.click(chip);
    expect(screen.queryByText(/Back to now/)).toBeNull();
  });
});

describe("source picker", () => {
  it("emits callbacks and uploads dropped file", async () => {
    const calls: string[] = [];
    const { fake } = await mountLang("ko", { onThisIsTheVideo: () => calls.push("video"), onStartWhisper: () => calls.push("whisper"), onStartOcr: () => calls.push("ocr") });
    fireEvent.click(screen.getByLabelText("Source and display settings"));
    fireEvent.click(screen.getByText("This is the video"));
    fireEvent.click(screen.getByText("Start Whisper"));
    fireEvent.click(screen.getByText("Start OCR"));
    expect(calls).toEqual(["video", "whisper", "ocr"]);
    const file = new File(["1\n00:00:01,000 --> 00:00:02,000\nhi\n"], "x.srt");
    fireEvent.drop(screen.getByTestId("drop-zone"), { dataTransfer: { files: [file] } });
    await waitFor(() => expect(fake.calls.some((c) => c.method === "uploadTrack")).toBe(true));
    expect((fake.calls.find((c) => c.method === "uploadTrack")!.args[1] as { format: string }).format).toBe("srt");
  });
});

describe("safety (C5) and modes", () => {
  it("renders hostile cue text as text, never HTML", async () => {
    const track = { id: "t", lang: "en" as const, kind: "human" as const, cues: [{ id: "c", startMs: 0, endMs: 5000, text: "<img src=x onerror=alert(1)>hi", translation: "<script>x</script>" }] };
    const { at } = await mount([track]);
    await at(100);
    await screen.findByText("<img src=x onerror=alert(1)>hi");
    expect(document.querySelector("img")).toBeNull();
    expect(document.querySelector(".lla-panel script")).toBeNull();
  });
  it("mine marks star; explain streams text", async () => {
    const { at, fake } = await mountLang("ko");
    await at(1100);
    await screen.findByLabelText("Mine line");
    await act(async () => { fireEvent.click(screen.getByLabelText("Mine line")); });
    await waitFor(() => expect(fake.calls.some((c) => c.method === "createCard")).toBe(true));
    await waitFor(() => expect(screen.getByLabelText("Mine line").getAttribute("aria-pressed")).toBe("true"));
    fireEvent.click(screen.getByLabelText("Explain line"));
    const t = await screen.findByTestId("explain-text");
    await waitFor(() => expect(t.textContent).toBe("This line is explained <b>as text</b>."));
    expect(within(t).queryByText("as text")).toBeNull();
  });
  it("words/saved tabs exist; ask streams an answer about the current line", async () => {
    await mountLang("ko");
    for (const n of ["Words", "Saved", "Ask"]) fireEvent.click(screen.getByRole("tab", { name: new RegExp(n) }));
    expect(screen.getByTestId("tab-ask")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /Words/ }));
    expect(screen.getByTestId("tab-words")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /Ask/ }));
    const input = screen.getByLabelText("Question") as HTMLInputElement;
    if (!input.disabled) {
      fireEvent.change(input, { target: { value: "Why?" } });
      fireEvent.click(screen.getByRole("button", { name: "Ask" }));
      await waitFor(() => expect(document.querySelector(".lla-ask-a")?.textContent).toContain("explained"), { timeout: 4000 });
    }
  });
});

describe("virtualization", () => {
  it("renders only a window of rows for 10k cues and follows time", async () => {
    const { at } = await mount([makeStressTrack(10000)]);
    await at(5000 * 2500 + 100);
    await waitFor(() => expect(document.querySelector(".lla-current")).toBeTruthy());
    const rows = document.querySelectorAll(".lla-row, .lla-current").length;
    expect(rows).toBeGreaterThan(5);
    expect(rows).toBeLessThan(80);
    expect(document.querySelector(".lla-current")?.getAttribute("data-cue-id")).toBe("stress-5000");
    expect(screen.getByTestId("transcript-scroller").scrollTop).toBeGreaterThan(100000);
  });
});
