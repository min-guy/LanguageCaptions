import type { Envelope } from "../shared/protocol.js";

export const OFFSCREEN_PATH = "offscreen.html";

export interface OffscreenApi {
  hasDocument(): Promise<boolean>;
  create(): Promise<void>;
  send(message: Envelope): Promise<unknown>;
}

/** One multiplexed offscreen document (A12.1 E3): created lazily, reused for every module. */
export class OffscreenManager {
  private creating: Promise<void> | null = null;
  constructor(private readonly api: OffscreenApi) {}

  async ensure(): Promise<void> {
    if (await this.api.hasDocument()) return;
    this.creating ??= this.api.create().finally(() => { this.creating = null; });
    await this.creating;
  }

  async send(message: Envelope): Promise<unknown> {
    await this.ensure();
    return this.api.send(message);
  }
}

/** Real chrome.offscreen / chrome.runtime implementation. */
export function chromeOffscreenApi(): OffscreenApi {
  const c = chrome as typeof chrome & { runtime: { getContexts?: (f: unknown) => Promise<unknown[]> } };
  return {
    async hasDocument() {
      const ctx = await c.runtime.getContexts?.({ contextTypes: ["OFFSCREEN_DOCUMENT"] });
      return (ctx?.length ?? 0) > 0;
    },
    async create() {
      await chrome.offscreen.createDocument({
        url: OFFSCREEN_PATH,
        reasons: [chrome.offscreen.Reason.USER_MEDIA, chrome.offscreen.Reason.AUDIO_PLAYBACK],
        justification: "Capture tab audio/video, keep it audible, and process it for subtitles (ring buffer, PCM stream, OCR frames).",
      });
    },
    send: (message) => chrome.runtime.sendMessage(message),
  };
}
