import type { EngineClient } from "@lla/engine-client";
import type { Settings } from "@lla/shared-types";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type React from "react";
import { describe, expect, it } from "vitest";
import { EngineProvider } from "../../src/renderer/src/lib/engine";
import { helpLangFor } from "../../src/renderer/src/lib/settings";
import Languages from "../../src/renderer/src/screens/settings/languages";
import Offline from "../../src/renderer/src/screens/settings/offline";
import Extras from "../../src/renderer/src/screens/settings/extras";

function fake() {
  let settings: Settings = { helpLang: "en", targetLangs: ["ja"], offlineMode: false, user: {}, device: {} };
  const puts: Settings[] = [];
  const client = {
    getSettings: async () => settings,
    putSettings: async (s: Settings) => { puts.push(s); settings = s; return s; },
    offlineStatus: async () => ({
      offlineMode: settings.offlineMode, fullyOffline: false,
      assets: [{ id: "llm-qwen3-4b", kind: "llm", installed: false, sizeGb: 2.5 }],
      features: [{ feature: "dictionary", available: true }, { feature: "explain", available: false, missingAssets: ["llm-qwen3-4b"] }],
    }),
    downloadAllAssets: async () => ({ jobs: [] }),
    tools: async () => ({ tools: [
      { id: "ffmpeg", label: "FFmpeg", neededFor: "video", required: true, found: true, path: "C:/app/resources/bin/ffmpeg.exe", bundled: true },
      { id: "java", label: "Java runtime", neededFor: "Vietnamese", required: false, found: false, bundled: false, installHint: "winget install EclipseAdoptium.Temurin.21.JRE" },
    ] }),
    jobs: async () => ({ jobs: [] }),
    on: () => () => undefined,
  };
  return { client: client as unknown as EngineClient, puts };
}
const wrap = (client: EngineClient, el: React.ReactElement) =>
  render(<EngineProvider client={client} info={{ mode: "mock", status: "running", restarts: 0 }}>{el}</EngineProvider>);

describe("settings (3H)", () => {
  it("changes the help language and per-target overrides", async () => {
    const f = fake(); const user = userEvent.setup();
    wrap(f.client, <Languages />);
    await user.selectOptions(await screen.findByLabelText("Help language"), "de");
    await waitFor(() => expect(f.puts.at(-1)?.helpLang).toBe("de"));
    await user.selectOptions(screen.getByLabelText("Help language for Japanese"), "ru");
    await waitFor(() => expect((f.puts.at(-1)?.user as { helpLangOverrides: Record<string, string> }).helpLangOverrides.ja).toBe("ru"));
    expect(helpLangFor(f.puts.at(-1), "ja")).toBe("ru");
    expect(helpLangFor(f.puts.at(-1), "ko")).toBe("de");
  });

  it("lists missing assets per feature and toggles offline mode", async () => {
    const f = fake(); const user = userEvent.setup();
    wrap(f.client, <Offline />);
    const table = await screen.findByTestId("readiness");
    expect(table.textContent).toContain("llm-qwen3-4b");
    await user.click(screen.getByRole("checkbox", { name: "Offline mode" }));
    await waitFor(() => expect(f.puts.at(-1)?.offlineMode).toBe(true));
  });

  it("shows which extras were found and how to install missing ones", async () => {
    const f = fake();
    wrap(f.client, <Extras />);
    expect((await screen.findByTestId("tool-ffmpeg")).textContent).toContain("included with the app");
    expect(screen.getByTestId("tool-java").textContent).toContain("winget install EclipseAdoptium.Temurin.21.JRE");
    expect(screen.getByTestId("tool-java").textContent).toContain("(optional)");
  });
});
