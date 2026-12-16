import type { EngineClient } from "@lla/engine-client";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EngineProvider } from "../../src/renderer/src/lib/engine";
import Worker from "../../src/renderer/src/screens/settings/worker";

describe("Settings → Other computer (8B)", () => {
  it("pairs, shows the worker and changes what it does", async () => {
    const calls: unknown[] = [];
    let state = { paired: false, roles: [] as string[] };
    const client = {
      request: async (method: string, path: string, o?: { body?: { roles?: string[] } }) => {
        calls.push([method, path, o?.body]);
        if (method === "POST") state = { paired: true, url: "http://192.168.1.20:8765", roles: ["asr", "mt", "llm"], reachable: true, info: { gpu: "RTX 4090", vramGb: 24, models: { asr: "asr-whisper-large-v3", mt: "mt-x" } } } as typeof state;
        if (method === "PUT") state = { ...state, roles: o!.body!.roles! };
        return state;
      },
    } as unknown as EngineClient;
    render(<EngineProvider client={client} info={{ mode: "mock", status: "running", restarts: 0 }}><Worker /></EngineProvider>);
    await waitFor(() => screen.getByLabelText("Address"));
    fireEvent.change(screen.getByLabelText("Address"), { target: { value: "http://192.168.1.20:8765" } });
    fireEvent.change(screen.getByLabelText("Pairing code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    await waitFor(() => expect(screen.getByTestId("worker-state").textContent).toContain("RTX 4090 (24 GB)"));
    expect(screen.getByText(/no model there yet/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/AI assistant/));
    await waitFor(() => expect(calls.at(-1)).toEqual(["PUT", "/remote-worker", { roles: ["asr", "mt"] }]));
  });
});
