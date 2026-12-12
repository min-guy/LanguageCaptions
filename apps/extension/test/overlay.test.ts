// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import overlayModule from "../src/content/overlay/index.js";

describe("on-video overlay", () => {
  it("renders the line with word states and translation, asks the panel for glosses, and turns off", async () => {
    const v = document.createElement("video");
    v.getBoundingClientRect = () => ({ left: 0, top: 0, right: 640, bottom: 360, width: 640, height: 360, x: 0, y: 0, toJSON: () => ({}) });
    document.body.append(v);
    let handler: (type: string, payload: unknown) => unknown = () => undefined;
    const send = vi.fn(async () => ({ ok: true }));
    overlayModule({ send, onMain: () => () => {}, onMessage: (fn) => { handler = fn; return () => {}; } });

    const line = { cueId: "c1", lang: "ko", text: "안녕 친구", translation: "Hi friend",
      tokens: [{ surface: "안녕", start: 0, end: 2, isWord: true, state: "known" }, { surface: "친구", start: 3, end: 5, isWord: true, state: "unknown" }] };
    expect(handler("overlay.update", { enabled: true, line })).toEqual({ ok: true });
    const root = document.querySelector("[data-lla-overlay]")!.shadowRoot!;
    const words = root.querySelectorAll<HTMLElement>(".w");
    expect(Array.from(words).map((w) => w.dataset.s)).toEqual(["known", "unknown"]);
    expect(root.querySelector(".line")!.textContent).toBe("안녕 친구");
    expect(root.querySelector(".tr")!.textContent).toBe("Hi friend");

    words[1]!.dispatchEvent(new MouseEvent("click"));
    expect(send).toHaveBeenCalledWith("overlay.click", { cueId: "c1", tokenIndex: 1 }, { kind: "panel" });
    vi.useFakeTimers();
    words[1]!.dispatchEvent(new MouseEvent("mouseenter"));
    vi.advanceTimersByTime(200);
    vi.useRealTimers();
    expect(send).toHaveBeenCalledWith("overlay.hover", expect.objectContaining({ tokenIndex: 1, lang: "ko" }), { kind: "panel" });
    handler("overlay.update", { gloss: { cueId: "c1", tokenIndex: 1, text: "friend" } });
    expect(root.querySelector(".pop")!.textContent).toBe("친구friend");

    handler("overlay.update", { enabled: false });
    expect(document.querySelector("[data-lla-overlay]")).toBeNull();
  });
});
