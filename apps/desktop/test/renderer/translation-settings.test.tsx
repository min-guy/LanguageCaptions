import type { EngineClient } from "@lla/engine-client";
import type { Settings } from "@lla/shared-types";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { EngineProvider } from "../../src/renderer/src/lib/engine";
import Translation, { type TranslationStatus } from "../../src/renderer/src/screens/settings/translation";

function fake() {
  let settings: Settings = { helpLang: "en", targetLangs: ["ko"], offlineMode: false, user: {}, device: {} };
  let status: TranslationStatus = { provider: "local", geminiModel: "gemini-flash-latest", hasGeminiKey: false, localContext: false, offline: false };
  const calls: [string, string, unknown][] = [];
  const client = {
    getSettings: async () => settings,
    putSettings: async (s: Settings) => { settings = s; return s; },
    request: async (method: string, path: string, opts?: { body?: { key?: string } }) => {
      calls.push([method, path, opts?.body]);
      if (path === "/translation/gemini-key") status = { ...status, hasGeminiKey: !!opts?.body?.key };
      if (path === "/translation/gemini-test") return { ok: true, sample: "Hello, nice to meet you." };
      return status;
    },
    on: () => () => undefined,
  };
  return { client: client as unknown as EngineClient, calls, settings: () => settings };
}

describe("Settings → Translation", () => {
  it("chooses Gemini, saves the key without showing it, and tests it", async () => {
    const f = fake(); const user = userEvent.setup();
    render(<EngineProvider client={f.client} info={{ mode: "mock", status: "running", restarts: 0 }}><Translation /></EngineProvider>);
    expect((await screen.findByTestId("local-context")).textContent).toContain("Hy-MT2");
    await user.click(screen.getByRole("radio", { name: /Gemini/ }));
    await waitFor(() => expect((f.settings().user as { translation?: { provider?: string } }).translation?.provider).toBe("gemini"));
    const input = screen.getByLabelText("Gemini API key") as HTMLInputElement;
    expect(input.type).toBe("password");
    await user.type(input, "secret-1");
    await user.click(screen.getByRole("button", { name: "Save key" }));
    await waitFor(() => expect(f.calls).toContainEqual(["PUT", "/translation/gemini-key", { key: "secret-1" }]));
    expect(input.value).toBe("");
    expect(JSON.stringify(f.settings())).not.toContain("secret-1");
    await user.click(await screen.findByRole("button", { name: "Test" }));
    expect((await screen.findByRole("status")).textContent).toContain("Hello, nice to meet you.");
  });
});
