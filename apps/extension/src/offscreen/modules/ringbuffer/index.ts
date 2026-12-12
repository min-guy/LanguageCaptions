import { BaseOffscreenModule } from "@lla/adapters-core";
import { encodeWav, PcmRing, resample, toBase64, toPcm16 } from "./ring.js";

type Msg =
  | { op: "clip"; fromWallMs: number; toWallMs: number }
  | { op: "pcm.start"; sessionId: string }
  | { op: "pcm.stop" }
  | { op: "status" };

/**
 * 5E: owns the tab-capture stream. Keeps the tab audible (AudioContext → speakers, E2), keeps the last 60 s of
 * audio in a ring buffer for mining clips, and streams 16 kHz mono PCM to the engine on request (6D/6E/6F).
 * The video track stays idle until OCR (6G) asks for frames.
 */
export class TabCaptureModule extends BaseOffscreenModule {
  readonly id = "tabcapture";
  private ctx: AudioContext | null = null;
  private node: ScriptProcessorNode | null = null;
  private ring: PcmRing | null = null;
  private pcmSession: string | null = null;
  private pcmPending: Float32Array[] = [];
  private pcmStartWall = 0;
  stream: MediaStream | null = null;

  override async onStart(stream: MediaStream | null): Promise<void> {
    if (!stream) throw new Error("tabcapture needs a stream");
    this.stream = stream;
    const ctx = new AudioContext();
    const src = ctx.createMediaStreamSource(new MediaStream(stream.getAudioTracks()));
    src.connect(ctx.destination); // keep the tab audible
    const node = ctx.createScriptProcessor(4096, 2, 1);
    this.ring = new PcmRing(ctx.sampleRate, 60);
    node.onaudioprocess = (e) => {
      const ch0 = e.inputBuffer.getChannelData(0);
      const ch1 = e.inputBuffer.numberOfChannels > 1 ? e.inputBuffer.getChannelData(1) : ch0;
      const mono = new Float32Array(ch0.length);
      for (let i = 0; i < mono.length; i++) mono[i] = (ch0[i]! + ch1[i]!) / 2;
      const now = Date.now();
      this.ring!.push(mono, now);
      if (this.pcmSession) this.queuePcm(mono, now, ctx.sampleRate);
    };
    const sink = ctx.createGain();
    sink.gain.value = 0;
    src.connect(node);
    node.connect(sink).connect(ctx.destination); // processor must be connected to run
    this.ctx = ctx;
    this.node = node;
    await super.onStart(stream);
  }

  private queuePcm(mono: Float32Array, now: number, rate: number): void {
    if (this.pcmPending.length === 0) this.pcmStartWall = now - (mono.length / rate) * 1000;
    this.pcmPending.push(mono);
    const total = this.pcmPending.reduce((n, c) => n + c.length, 0);
    if (total < rate * 0.5) return; // ~500 ms chunks
    const all = new Float32Array(total);
    let o = 0;
    for (const c of this.pcmPending) { all.set(c, o); o += c.length; }
    this.pcmPending = [];
    const pcm = toPcm16(resample(all, rate, 16000));
    void chrome.runtime.sendMessage({ lla: 1, type: "audio.pcm", payload: { sessionId: this.pcmSession, startWallMs: this.pcmStartWall, b64: toBase64(new Uint8Array(pcm.buffer)) } }).catch(() => undefined);
  }

  override async onMessage(raw: unknown): Promise<unknown> {
    const m = raw as Msg;
    if (m.op === "status") return { running: this.running, bufferedMs: this.ring ? this.ring.endMs - this.ring.startMs : 0, pcm: !!this.pcmSession };
    if (m.op === "pcm.start") { this.pcmSession = m.sessionId; this.pcmPending = []; return { ok: true }; }
    if (m.op === "pcm.stop") { this.pcmSession = null; this.pcmPending = []; return { ok: true }; }
    if (m.op === "clip") {
      if (!this.ring || !this.ctx) return { ok: false, error: "not capturing" };
      // wait until the clip end has been captured (cue just ended)
      for (let i = 0; i < 20 && this.ring.endMs < m.toWallMs; i++) await new Promise((r) => setTimeout(r, 100));
      const samples = this.ring.slice(m.fromWallMs, m.toWallMs);
      if (samples.length === 0) return { ok: false, error: "clip is no longer buffered" };
      const wav = encodeWav(resample(samples, this.ctx.sampleRate, 22050), 22050);
      return { ok: true, audioBase64: toBase64(wav), audioMime: "audio/wav" };
    }
    return { ok: false, error: "unknown op" };
  }

  override async onStop(): Promise<void> {
    this.node?.disconnect();
    await this.ctx?.close().catch(() => undefined);
    this.ctx = null; this.node = null; this.ring = null; this.pcmSession = null; this.stream = null;
    await super.onStop();
  }
}

export default new TabCaptureModule();
