import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render } from "@testing-library/react";
import { act } from "react";
import { SessionView } from "@lla/engine-client";
import { EchoPlayerControls } from "@lla/adapters-core";
import type { Lang, LookupResult, SubtitleTrack } from "@lla/shared-types";
import { SidePanel } from "../src/SidePanel.js";
import { FakeEngine } from "../src/testing/fake-engine.js";
import type { PanelExtras, SidePanelProps } from "../src/types.js";

export const LANGS = ["ja", "ko", "zh", "vi", "de", "ru"] as const;
const fx = (p: string) => JSON.parse(readFileSync(resolve(process.cwd(), "../../fixtures/episodes", p), "utf8"));
export const loadEpisode = (lang: string) => ({
  track: fx(`${lang}/track.json`) as SubtitleTrack,
  lookups: fx(`${lang}/lookups.json`) as Record<string, LookupResult>,
  media: fx(`${lang}/media.json`),
});

export async function mount(tracks: SubtitleTrack[], extra: PanelExtras & Pick<SidePanelProps, "spokenLang" | "onSpokenLang"> & { lookups?: Record<string, LookupResult> } = {}) {
  const fake = new FakeEngine({ tracks, ...(extra.lookups ? { lookups: extra.lookups } : {}) });
  const session = new SessionView(fake.asClient(), "s1");
  const controls = new EchoPlayerControls();
  const r = render(<SidePanel session={session} engine={fake.asClient()} host="desktop" controls={controls} {...extra} />);
  await act(async () => { await Promise.resolve(); });
  const at = (timeMs: number, paused = true) => act(() => { session.updatePlayback({ sessionId: "s1", timeMs, rate: 1, paused }); });
  return { ...r, fake, session, controls, at };
}
export async function mountLang(lang: string, extra: PanelExtras = {}) {
  const ep = loadEpisode(lang);
  return { ep, ...(await mount([ep.track], { lookups: ep.lookups, ...extra })) };
}
export type { Lang };
