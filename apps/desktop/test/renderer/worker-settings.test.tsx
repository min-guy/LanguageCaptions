import type { EngineClient } from "@lla/engine-client";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { EngineProvider } from "../../src/renderer/src/lib/engine";
import HomeNetwork from "../../src/renderer/src/screens/settings/worker";

function setup(over: Partial<Record<string, (body?: Record<string, unknown>) => unknown>> = {}) {
  const calls: unknown[] = [];
  let worker: Record<string, unknown> = { paired: false, roles: [] };
  let share: Record<string, unknown> = { on: false, wanted: false, name: "laptop", port: 8765, addresses: ["10.0.0.12"], paired: 0, models: { asr: "asr-whisper-small", mt: null, llm: null }, firewall: { kind: "ufw", text: "Run this:", command: "sudo ufw allow from 10.0.0.0/24 to any port 8765" } };
  const client = {
    request: async (method: string, path: string, o?: { body?: Record<string, unknown> }) => {
      calls.push([method, path, o?.body]);
      const key = `${method} ${path}`;
      if (over[key]) return over[key]!(o?.body);
      if (key === "GET /remote-worker/discover") return { computers: [{ name: "desktop", address: "10.0.0.27", port: 8765, gpu: "RTX 4060 Ti" }] };
      if (key === "POST /remote-worker/pair") worker = { paired: true, url: "http://10.0.0.27:8765", roles: ["asr", "mt", "llm"], reachable: true, info: { gpu: "RTX 4060 Ti", vramGb: 16, models: { asr: "asr-whisper-large-v3", mt: "mt-hymt2-7b" } } };
      if (key === "PUT /remote-worker") worker = { ...worker, roles: o!.body!.roles };
      if (path === "/remote-worker") return worker;
      if (key === "PUT /share") share = { ...share, on: o!.body!.on, code: "482913" };
      if (path === "/share") return share;
      return worker;
    },
  } as unknown as EngineClient;
  render(<EngineProvider client={client} info={{ mode: "mock", status: "running", restarts: 0 }}><MemoryRouter><HomeNetwork /></MemoryRouter></EngineProvider>);
  return calls;
}

describe("Settings → Home network (8B)", () => {
  it("finds the strong computer, connects with its code, chooses what it does", async () => {
    const calls = setup();
    await waitFor(() => screen.getByText("desktop"));
    expect(screen.getByText(/RTX 4060 Ti/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    fireEvent.change(screen.getByLabelText("Pairing code"), { target: { value: "48a2 913" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(screen.getByTestId("worker-state").textContent).toContain("RTX 4060 Ti (16 GB)"));
    expect(calls).toContainEqual(["POST", "/remote-worker/pair", { url: "http://10.0.0.27:8765", code: "482913" }]);
    expect(screen.getByText(/no model for this yet/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/AI explanations/));
    await waitFor(() => expect(calls).toContainEqual(["PUT", "/remote-worker", { roles: ["asr", "mt"] }]));
  });

  it("shares this computer: shows the code, missing models and firewall help", async () => {
    setup({ "GET /remote-worker/discover": () => ({ computers: [] }) });
    await waitFor(() => screen.getByText(/No computer found/));
    fireEvent.click(screen.getByLabelText("Let other computers use this one"));
    await waitFor(() => expect(screen.getByTestId("share-code").textContent).toBe("482 913"));
    expect(screen.getByText(/translating subtitles, ai explanations and ask/)).toBeTruthy();
    expect(screen.getByText("sudo ufw allow from 10.0.0.0/24 to any port 8765")).toBeTruthy();
  });
});
