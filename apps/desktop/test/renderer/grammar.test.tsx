import type { EngineClient } from "@lla/engine-client";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { EngineProvider } from "../../src/renderer/src/lib/engine";
import Grammar from "../../src/renderer/src/screens/grammar";

describe("grammar screen (8F)", () => {
  it("lists patterns of a studied language and saves a status", async () => {
    const puts: unknown[] = [];
    const client = {
      getSettings: async () => ({ targetLangs: ["ko"], helpLang: "en" }),
      request: async (method: string, path: string, o?: { body?: unknown }) => {
        if (method === "PUT") { puts.push([path, o?.body]); return o?.body; }
        expect(path).toBe("/grammar?lang=ko");
        return { patterns: [{ id: "ko.want", name: "-고 싶다", meaning: "want to do", status: "new", seen: 2, videos: 1,
          examples: [{ mediaId: "m1", title: "Ep 1", startMs: 5000, endMs: 6000, text: "집에 가고 싶어요" }] }] };
      },
    } as unknown as EngineClient;
    render(
      <EngineProvider client={client} info={{ mode: "mock", status: "running", restarts: 0 }}>
        <MemoryRouter><Grammar /></MemoryRouter>
      </EngineProvider>,
    );
    await waitFor(() => expect(screen.getByText("집에 가고 싶어요")).toBeTruthy());
    expect(screen.getByText("2 lines in 1 video")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "known" }));
    expect(puts).toEqual([["/grammar/ko.want", { status: "known" }]]);
  });
});
