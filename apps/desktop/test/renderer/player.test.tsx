import type { EngineClient } from "@lla/engine-client";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import { EngineProvider } from "../../src/renderer/src/lib/engine";
import Player, { playbackState } from "../../src/renderer/src/screens/player";

const media = { mediaId: "m1", source: "local" as const, title: "Ep 1" };
const track = {
  id: "t1", lang: "ja" as const, kind: "human" as const,
  cues: [{ id: "c1", startMs: 0, endMs: 2000, text: "猫が好き", translation: "I like cats",
    tokens: [{ surface: "猫", lemma: "猫", pos: "noun", start: 0, end: 1, isWord: true }] }],
};

function fakeClient() {
  const handlers: Record<string, ((p: unknown) => void)[]> = {};
  const sent: unknown[] = [];
  const client = {
    baseUrl: "http://127.0.0.1:1", token: "tok",
    request: async (_m: string, path: string) => {
      if (path.endsWith("/playback")) return { mediaId: "m1", status: "ready", streamPath: "/api/v1/media/m1/stream", subOffsetMs: 200, lastPositionMs: 5000 };
      return {};
    },
    getMedia: async () => ({ media, tracks: [track], subOffsetMs: 200, comprehension: { score: 0.5 } }),
    createSession: async () => ({ sessionId: "s1", mediaId: "m1" }),
    mediaUrl: (p: string) => `http://127.0.0.1:1${p}?token=tok`,
    jobs: async () => ({ jobs: [] }),
    getSettings: async () => ({ helpLang: "en", targetLangs: ["ja"], offlineMode: false, user: {}, device: {} }),
    putSettings: async (s: unknown) => s,
    on: (type: string, h: (p: unknown) => void) => { (handlers[type] ??= []).push(h); return () => undefined; },
    attach: () => { setTimeout(() => handlers["session.tracks"]?.forEach((h) => h({ sessionId: "s1", tracks: [track] })), 0); },
    detach: () => undefined,
    sendPlayback: (s: unknown) => { sent.push(s); return true; },
    lookup: async () => ({ token: track.cues[0]!.tokens[0], entries: [], sourceChain: [], seenCount: 0, examples: [] }),
  };
  return { client: client as unknown as EngineClient, sent };
}

describe("desktop player host (3A)", () => {
  it("plays the stream with the token and hosts the side panel with the tracks", async () => {
    const { client, sent } = fakeClient();
    render(
      <EngineProvider client={client} info={{ mode: "mock", status: "running", restarts: 0 }}>
        <MemoryRouter initialEntries={["/player?mediaId=m1"]}>
          <Routes><Route path="/player" element={<Player />} /></Routes>
        </MemoryRouter>
      </EngineProvider>,
    );
    const video = await screen.findByTestId("player-video");
    expect(video.getAttribute("src")).toBe("http://127.0.0.1:1/api/v1/media/m1/stream?token=tok");
    await waitFor(() => expect(screen.getByTestId("panel-slot").textContent).toContain("猫が好き"));
    expect(sent.length).toBeGreaterThan(0);
  });

  it("reports PlaybackState in ms", () => {
    const v = { currentTime: 1.25, playbackRate: 0.9, paused: false } as HTMLVideoElement;
    expect(playbackState("s", v)).toEqual({ sessionId: "s", timeMs: 1250, rate: 0.9, paused: false });
  });
});

describe("watch in context on the site", () => {
  it("builds a page link at the card's moment", async () => {
    const { pageAt } = await import("../../src/renderer/src/screens/player/index.js");
    expect(pageAt("https://www.ondemandkorea.com/en/player/vod/joy-of-life?contentId=500959", 83500)).toBe("https://www.ondemandkorea.com/en/player/vod/joy-of-life?contentId=500959#lla-t=83500");
    expect(pageAt("https://www.youtube.com/watch?v=AAAAAAAAAAA", 83500)).toBe("https://www.youtube.com/watch?v=AAAAAAAAAAA&t=83s");
    expect(pageAt("https://x.example/a", undefined)).toBe("https://x.example/a");
  });
});
