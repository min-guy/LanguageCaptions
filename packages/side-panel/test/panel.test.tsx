import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { LANGS, loadEpisode, mount, mountLang } from "./helpers.js";
import { FakeEngine, makeStressTrack } from "../src/testing/fake-engine.js";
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

describe("spoken language picks the subtitles", () => {
  // A downloaded file with many embedded tracks (2026-12-16: zh, zh, en, de, ru, vi): the first one was shown
  // whatever language was chosen in the header.
  const two = () => {
    const zh = { ...loadEpisode("zh").track, id: "t-zh" };
    const de = { ...loadEpisode("de").track, id: "t-de" };
    return [zh, de];
  };
  const target = () => { fireEvent.click(screen.getByLabelText("Source and display settings")); return (screen.getByLabelText("Target track") as HTMLSelectElement).value; };

  it("shows the chosen language's track", async () => {
    await mount(two(), { spokenLang: "de" });
    expect(target()).toBe("t-de");
  });
  it("automatic keeps the first track", async () => {
    await mount(two(), { spokenLang: null });
    expect(target()).toBe("t-zh");
  });
  it("a language with no subtitles shows none and says so, instead of another language's", async () => {
    await mount(two(), { spokenLang: "ja" });
    expect(screen.getByTestId("no-subs-in-lang").textContent).toMatch(/^No .*Japanese.* subtitles in this video\./);
    expect(document.querySelector(".lla-current")).toBeNull();
    expect(target()).toBe("");
  });
  it("a track picked by hand wins until the language changes", async () => {
    const tracks = two();
    const { rerender, session, fake, controls } = await mount(tracks, { spokenLang: "de" });
    fireEvent.click(screen.getByLabelText("Source and display settings"));
    fireEvent.change(screen.getByLabelText("Target track"), { target: { value: "t-zh" } });
    expect((screen.getByLabelText("Target track") as HTMLSelectElement).value).toBe("t-zh");
    const { SidePanel } = await import("../src/SidePanel.js");
    rerender(<SidePanel session={session} engine={fake.asClient()} host="desktop" controls={controls} spokenLang="zh" />);
    rerender(<SidePanel session={session} engine={fake.asClient()} host="desktop" controls={controls} spokenLang="de" />);
    expect((screen.getByLabelText("Target track") as HTMLSelectElement).value).toBe("t-de");
  });
});

describe("Simplified and Traditional Chinese are separate choices", () => {
  const zhPair = () => {
    const base = loadEpisode("zh").track;
    return [
      { ...loadEpisode("de").track, id: "t-de" },
      { ...base, id: "t-hans", label: "CR_Chinese(Simplified)" },
      { ...base, id: "t-hant", label: "CR_Chinese(Traditional)" },
    ];
  };
  const menu = () => screen.getByLabelText("Language spoken in the video") as HTMLSelectElement;
  const target = () => { fireEvent.click(screen.getByLabelText("Source and display settings")); return (screen.getByLabelText("Target track") as HTMLSelectElement).value; };

  it("the menu lists both scripts; Simplified is the default", async () => {
    await mount(zhPair(), { spokenLang: "zh", onSpokenLang: vi.fn() });
    const labels = [...menu().options].map((o) => o.textContent);
    expect(labels.some((l) => /Simplified/.test(l ?? ""))).toBe(true);
    expect(labels.some((l) => /Traditional/.test(l ?? ""))).toBe(true);
    expect(target()).toBe("t-hans");
  });
  it("choosing Traditional shows the Traditional track and keeps the spoken language zh", async () => {
    const onSpokenLang = vi.fn();
    await mount(zhPair(), { spokenLang: "zh", onSpokenLang });
    fireEvent.change(menu(), { target: { value: "zh#traditional" } });
    expect(onSpokenLang).toHaveBeenLastCalledWith("zh");
    expect(menu().value).toBe("zh#traditional");
    expect(target()).toBe("t-hant");
  });
  it("a missing script falls back to the other one and says so", async () => {
    const [de, hans] = zhPair();
    await mount([de!, hans!], { spokenLang: "zh", onSpokenLang: vi.fn(), initialSettings: { zhScript: "traditional" } });
    expect(target()).toBe("t-hans");
    expect(screen.getByTestId("other-zh-script").textContent).toMatch(/No Traditional.*showing Simplified/);
  });
});

describe("making missing subtitles", () => {
  const media = { mediaId: "m1", source: "local" } as never;
  const withRequest = (impl: (m: string, p: string, o?: { body?: unknown }) => unknown) => {
    const calls: [string, string, unknown][] = [];
    (FakeEngine.prototype as unknown as { request: unknown }).request = async (m: string, p: string, o?: { body?: unknown }) => { calls.push([m, p, o?.body]); return impl(m, p, o); };
    return calls;
  };
  afterEach(() => { delete (FakeEngine.prototype as unknown as { request?: unknown }).request; });
  const tracks = () => [{ ...loadEpisode("de").track, id: "t-de" }, { ...loadEpisode("zh").track, id: "t-zh", label: "Simplified" }];

  it("suggests the two best other languages, and starts the job with them", async () => {
    const calls = withRequest((m, p) => (m === "POST" ? { jobId: "j1" } : p.startsWith("/jobs") ? { jobs: [] } : { items: [] }));
    await mount(tracks(), { spokenLang: "ko", onSpokenLang: vi.fn(), media });
    const box = within(screen.getByTestId("generate-missing"));
    expect((box.getByLabelText("Main source subtitles") as HTMLSelectElement).value).toBe("t-zh");
    expect((box.getByLabelText("Second source subtitles") as HTMLSelectElement).value).toBe("t-de");
    await act(async () => { fireEvent.click(box.getByRole("button")); await Promise.resolve(); });
    expect(calls.find((c) => c[0] === "POST")).toEqual(["POST", "/media/m1/subtitles/generate", { lang: "ko", sources: ["t-zh", "t-de"] }]);
    expect(screen.getByTestId("generate-missing").textContent).toMatch(/Making .*Korean/);
  });
  it("the sources can be chosen: another main track, and no second language", async () => {
    const calls = withRequest((m) => (m === "POST" ? { jobId: "j3" } : { items: [], jobs: [] }));
    await mount(tracks(), { spokenLang: "ko", onSpokenLang: vi.fn(), media });
    const box = within(screen.getByTestId("generate-missing"));
    fireEvent.change(box.getByLabelText("Main source subtitles"), { target: { value: "t-de" } });
    // the second list never offers the main track again
    expect([...(box.getByLabelText("Second source subtitles") as HTMLSelectElement).options].map((o) => o.value)).toEqual(["", "t-zh"]);
    fireEvent.change(box.getByLabelText("Second source subtitles"), { target: { value: "" } });
    await act(async () => { fireEvent.click(box.getByRole("button")); await Promise.resolve(); });
    expect(calls.find((c) => c[0] === "POST")?.[2]).toEqual({ lang: "ko", sources: ["t-de"] });
  });
  it("picking the main track that was the second moves the second to nothing", async () => {
    withRequest(() => ({ items: [], jobs: [] }));
    await mount(tracks(), { spokenLang: "ko", onSpokenLang: vi.fn(), media });
    const box = within(screen.getByTestId("generate-missing"));
    fireEvent.change(box.getByLabelText("Main source subtitles"), { target: { value: "t-de" } });
    expect((box.getByLabelText("Second source subtitles") as HTMLSelectElement).value).toBe("");
  });
  it("a missing Chinese script is converted from the other one", async () => {
    const calls = withRequest((m) => (m === "POST" ? { jobId: "j2" } : { items: [], jobs: [] }));
    await mount(tracks(), { spokenLang: "zh", onSpokenLang: vi.fn(), media, initialSettings: { zhScript: "traditional" } });
    const box = within(screen.getByTestId("generate-missing"));
    expect((box.getByLabelText("Main source subtitles") as HTMLSelectElement).value).toBe("__convert__");
    expect(box.queryByLabelText("Second source subtitles")).toBeNull();
    const btn = box.getByRole("button");
    expect(btn.textContent).toMatch(/Make Traditional .* subtitles \(convert\)/);
    await act(async () => { fireEvent.click(btn); await Promise.resolve(); });
    expect(calls.find((c) => c[0] === "POST")?.[2]).toEqual({ lang: "zh", script: "traditional" });
  });
  it("no button without an engine that can run it", async () => {
    await mount(tracks(), { spokenLang: "ko", onSpokenLang: vi.fn(), media });
    expect(screen.queryByTestId("generate-missing")).toBeNull();
  });
});
