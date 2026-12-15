import type { EngineClient } from "@lla/engine-client";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import { EngineProvider } from "../../src/renderer/src/lib/engine";
import Library from "../../src/renderer/src/screens/library";

function fakeClient() {
  const calls: { method: string; path: string; o?: { body?: unknown; query?: Record<string, unknown> } }[] = [];
  const tree = [{ name: "Korean", path: "Korean", count: 1, children: [{ name: "Dramas", path: "Korean/Dramas", count: 1, children: [] }] }];
  const client = {
    baseUrl: "http://127.0.0.1:1", token: "tok",
    request: async (method: string, path: string, o?: { body?: unknown; query?: Record<string, unknown> }) => {
      calls.push({ method, path, o });
      if (path === "/library") {
        const at = String(o?.query?.path ?? "");
        return at === "Korean"
          ? { root: "/home/u/Videos/Language Library", path: "Korean", tree, folders: [{ name: "Dramas", path: "Korean/Dramas", count: 1 }],
              items: [{ name: "Joy of Life E01.mp4", path: "Korean/Joy of Life E01.mp4", mediaId: "m1" }] }
          : { root: "/home/u/Videos/Language Library", path: "", tree, folders: [{ name: "Korean", path: "Korean", count: 1 }], items: [] };
      }
      if (path === "/library/ready") return { tgt: "en", states: { m1: "older" } };
      if (path === "/library/prepare") return { jobIds: ["j1"], skipped: { ready: 2, busy: 0, noSubtitles: 0 } };
      return { path: "x" };
    },
    listMedia: async () => ({ items: [{ media: { mediaId: "m1", source: "local", title: "Joy of Life", durationMs: 2_686_000 }, lang: "ko", addedAt: "2026-01-01", comprehension: { score: 0.34 } }], total: 1 }),
    mediaUrl: (p: string) => `http://127.0.0.1:1${p}?token=tok`,
    jobs: async () => ({ jobs: [] }),
    getSettings: async () => ({ helpLang: "en", user: {} }),
    on: () => () => undefined,
  };
  return { client: client as unknown as EngineClient, calls };
}

describe("library (folders on disk)", () => {
  it("browses folders, shows videos with thumbnails, renames and moves", async () => {
    const { client, calls } = fakeClient();
    render(
      <EngineProvider client={client} info={{ mode: "mock", status: "running", restarts: 0 }}>
        <MemoryRouter initialEntries={["/library"]}><Routes><Route path="/library" element={<Library />} /></Routes></MemoryRouter>
      </EngineProvider>,
    );
    fireEvent.click(await screen.findByText("Korean", { selector: ".lib-title" }));
    expect(await screen.findByText("Joy of Life E01")).toBeTruthy();
    expect(screen.getByText("34% known")).toBeTruthy();
    expect(screen.getByText("44:46")).toBeTruthy();
    expect(document.querySelector(".lib-thumb img")?.getAttribute("src")).toContain("/media/m1/thumb");
    expect(screen.getByText("Dramas", { selector: ".lib-row-name" })).toBeTruthy(); // sidebar tree expanded to the current folder

    fireEvent.click(screen.getAllByText("Rename")[1]!);
    const input = screen.getByLabelText("Name") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "Episode 1" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(calls.some((c) => c.path === "/library/move" && JSON.stringify(c.o?.body) === JSON.stringify({ path: "Korean/Joy of Life E01.mp4", newName: "Episode 1" }))).toBe(true));

    const select = screen.getAllByRole("combobox").at(-1) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "Korean/Dramas" } });
    await waitFor(() => expect(calls.some((c) => c.path === "/library/move" && (c.o?.body as { toFolder?: string }).toFolder === "Korean/Dramas")).toBe(true));
  });

  it("translates a folder ahead with options and shows each video's state", async () => {
    const { client, calls } = fakeClient();
    render(
      <EngineProvider client={client} info={{ mode: "mock", status: "running", restarts: 0 }}>
        <MemoryRouter initialEntries={["/library?folder=Korean"]}><Routes><Route path="/library" element={<Library />} /></Routes></MemoryRouter>
      </EngineProvider>,
    );
    expect(await screen.findByText("older translation")).toBeTruthy();
    fireEvent.click(document.querySelector(".lib-head .primary")!);
    const dialog = await screen.findByRole("dialog", { name: "Translate ahead" });
    expect(dialog.textContent).toContain("Translate ahead: Korean");
    fireEvent.click(screen.getByLabelText(/Make subtitles first/));
    fireEvent.click(screen.getByText("Start"));
    await waitFor(() => expect(calls.find((c) => c.path === "/library/prepare")?.o?.body).toEqual({ paths: ["Korean"], mediaIds: [], transcribe: false, redo: true }));
    expect(await screen.findByText(/Translating 1 video ahead.*2 already translated/)).toBeTruthy();
  });
});
