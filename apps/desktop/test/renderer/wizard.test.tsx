// End-to-end wizard flow against the real mock engine (HTTP + WebSocket job progress).
import { EngineClient } from "@lla/engine-client";
import { startMockEngine, type RunningMockEngine } from "@lla/mock-engine";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { request } from "node:http";
import WebSocket from "ws";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { Wizard } from "../../src/renderer/src/components/Wizard";
import { EngineProvider } from "../../src/renderer/src/lib/engine";

/** happy-dom's fetch strips auth headers cross-origin; use a minimal Node http fetch for the engine. */
const nodeFetch = ((url: string, init: RequestInit = {}) => new Promise<Response>((ok, bad) => {
  const req = request(url, { method: init.method ?? "GET", headers: init.headers as Record<string, string> }, (res) => {
    const chunks: Buffer[] = [];
    res.on("data", (c: Buffer) => chunks.push(c));
    res.on("end", () => ok(new Response(Buffer.concat(chunks), { status: res.statusCode ?? 500 })));
  });
  req.on("error", bad);
  req.end(init.body as string | undefined);
})) as unknown as typeof fetch;

let engine: RunningMockEngine;
let client: EngineClient;
beforeAll(async () => {
  engine = await startMockEngine({ port: 0, host: "127.0.0.1", jobTickMs: 20 } as never);
  client = new EngineClient({ baseUrl: engine.url, token: "mock-token-dev", fetch: nodeFetch, WebSocket: WebSocket as never });
  client.connect();
});
afterAll(async () => { client.close(); await engine.close(); });

describe("setup wizard", () => {
  it("runs hardware -> languages -> models -> download -> dictionaries -> known words -> finish", async () => {
    const user = userEvent.setup();
    let done = false;
    render(<EngineProvider client={client}><Wizard onDone={() => { done = true; }} /></EngineProvider>);
    await waitFor(() => expect(screen.getByTestId("profile")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: /German/ })).toBeChecked()); // mock: all six selected
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Recommended models")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Download|Continue/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Next" })).toBeEnabled(), { timeout: 8000 });
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(await screen.findByRole("button", { name: /Download everything/ }));
    await waitFor(() => expect(screen.getByTestId("offline-status")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("button", { name: "Next" })).toBeEnabled(), { timeout: 8000 });
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Words you already know")).toBeInTheDocument();
    expect(screen.getByTestId("seed-de")).toBeInTheDocument(); // one known-words picker per language
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(await screen.findByRole("button", { name: "Finish" }));
    expect(done).toBe(true);
  });
});
