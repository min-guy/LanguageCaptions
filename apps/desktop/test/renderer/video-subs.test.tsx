import type { EngineClient } from "@lla/engine-client";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { VideoSubs } from "../../src/renderer/src/screens/player/VideoSubs";

const line = {
  cueId: "c1", lang: "ko", text: "안녕 세상", translation: "Hello world",
  tokens: [
    { surface: "안녕", start: 0, end: 2, isWord: true, state: "unknown" },
    { surface: " ", start: 2, end: 3, isWord: false, state: "unknown" },
    { surface: "세상", start: 3, end: 5, isWord: true, state: "learning" },
  ],
};

describe("on-video subtitles in the desktop player", () => {
  it("shows the line with word states and the optional translation; pauses on hover; clicks open the lookup", () => {
    const video = { paused: false, pause: vi.fn(function (this: { paused: boolean }) { this.paused = true; }), play: vi.fn(async () => undefined) };
    const onWord = vi.fn();
    const client = { lookup: vi.fn(async () => ({ entries: [], token: {} })) } as unknown as EngineClient;
    const { rerender } = render(<VideoSubs line={line} showTranslation client={client} helpLang="en" video={() => video as unknown as HTMLVideoElement} onWord={onWord} />);
    expect(screen.getByText("안녕").getAttribute("data-s")).toBe("unknown");
    expect(screen.getByText("세상").getAttribute("data-s")).toBe("learning");
    expect(screen.getByText("Hello world")).toBeTruthy();
    fireEvent.mouseEnter(screen.getByTestId("video-subs"));
    expect(video.pause).toHaveBeenCalled();
    fireEvent.click(screen.getByText("세상"));
    expect(onWord).toHaveBeenCalledWith("c1", 2);
    fireEvent.mouseLeave(screen.getByTestId("video-subs"));
    expect(video.play).toHaveBeenCalled();
    rerender(<VideoSubs line={line} showTranslation={false} client={client} helpLang="en" video={() => null} onWord={onWord} />);
    expect(screen.queryByText("Hello world")).toBeNull();
  });
});
