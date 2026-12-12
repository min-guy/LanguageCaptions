/** 5E: mono PCM ring buffer with wall-clock timestamps, WAV encoding and resampling (pure, testable). */

export class PcmRing {
  private readonly buf: Float32Array;
  private written = 0; // total samples ever written
  /** wall-clock ms of the sample at index `written` (i.e. end of the buffer) */
  private endWallMs = 0;

  constructor(readonly sampleRate: number, readonly seconds = 60) {
    this.buf = new Float32Array(Math.round(sampleRate * seconds));
  }

  push(chunk: Float32Array, endWallMs: number): void {
    const n = this.buf.length;
    for (let i = 0; i < chunk.length; i++) this.buf[(this.written + i) % n] = chunk[i]!;
    this.written += chunk.length;
    this.endWallMs = endWallMs;
  }

  get available(): number { return Math.min(this.written, this.buf.length); }
  get endMs(): number { return this.endWallMs; }
  get startMs(): number { return this.endWallMs - (this.available / this.sampleRate) * 1000; }

  /** Samples between two wall-clock times (clamped to what is buffered). */
  slice(fromWallMs: number, toWallMs: number): Float32Array {
    const a = Math.max(fromWallMs, this.startMs), b = Math.min(toWallMs, this.endWallMs);
    if (b <= a) return new Float32Array(0);
    const samplesFromEnd = (ms: number) => Math.round(((this.endWallMs - ms) / 1000) * this.sampleRate);
    const startIdx = this.written - samplesFromEnd(a);
    const endIdx = this.written - samplesFromEnd(b);
    const out = new Float32Array(Math.max(0, endIdx - startIdx));
    const n = this.buf.length;
    for (let i = 0; i < out.length; i++) out[i] = this.buf[(startIdx + i) % n]!;
    return out;
  }
}

export function resample(input: Float32Array, from: number, to: number): Float32Array {
  if (from === to || input.length === 0) return input;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const x = i * ratio, i0 = Math.floor(x), f = x - i0;
    out[i] = (input[i0] ?? 0) * (1 - f) + (input[i0 + 1] ?? input[i0] ?? 0) * f;
  }
  return out;
}

export function toPcm16(samples: Float32Array): Int16Array {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) { const s = Math.max(-1, Math.min(1, samples[i]!)); out[i] = s < 0 ? s * 0x8000 : s * 0x7fff; }
  return out;
}

export function encodeWav(samples: Float32Array, sampleRate: number): Uint8Array {
  const pcm = toPcm16(samples);
  const buf = new ArrayBuffer(44 + pcm.byteLength);
  const v = new DataView(buf);
  const str = (o: number, s: string) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + pcm.byteLength, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, sampleRate, true);
  v.setUint32(28, sampleRate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data"); v.setUint32(40, pcm.byteLength, true);
  new Uint8Array(buf, 44).set(new Uint8Array(pcm.buffer));
  return new Uint8Array(buf);
}

export function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
