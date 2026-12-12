import type { Cue, Lang, LookupRequest, LookupResult, PlaybackState, SubtitleTrack, WordState } from "@lla/shared-types";
import type { EngineClient } from "@lla/engine-client";

type Handler = (payload: any) => void;

export interface FakeEngineOptions {
  tracks: SubtitleTrack[];
  /** Fixture lookups keyed "<cueId>:<tokenIndex>". */
  lookups?: Record<string, LookupResult>;
  helpLang?: Lang;
  /** Artificial latency for lookup() in ms. */
  latencyMs?: number;
}

/**
 * In-memory stand-in for EngineClient for the demo page and tests. Pass to `new SessionView(fake.asClient(), id)`;
 * emits `session.tracks` on attach and `vocab.changed` on setWordState. Records calls.
 */
export class FakeEngine {
  readonly calls: Array<{ method: string; args: unknown[] }> = [];
  readonly words = new Map<number, WordState>();
  private handlers = new Map<string, Set<Handler>>();
  constructor(private readonly o: FakeEngineOptions) {}

  asClient(): EngineClient { return this as unknown as EngineClient; }

  on(type: string, h: Handler): () => void {
    let s = this.handlers.get(type);
    if (!s) this.handlers.set(type, (s = new Set()));
    s.add(h);
    return () => { s!.delete(h); };
  }
  emit(type: string, payload: unknown): void { for (const h of [...(this.handlers.get(type) ?? [])]) h(payload); }

  attach(sessionId: string): void {
    this.calls.push({ method: "attach", args: [sessionId] });
    queueMicrotask(() => this.emit("session.tracks", { sessionId, tracks: this.o.tracks }));
  }
  detach(sessionId: string): void { this.calls.push({ method: "detach", args: [sessionId] }); }
  sendPlayback(_s: PlaybackState): void {}

  async lookup(req: LookupRequest): Promise<LookupResult> {
    this.calls.push({ method: "lookup", args: [req] });
    if (this.o.latencyMs) await new Promise((r) => setTimeout(r, this.o.latencyMs));
    let cue: Cue | undefined;
    for (const t of this.o.tracks) { cue = t.cues?.find((c) => c.text === req.cueText); if (cue) break; }
    const hit = cue ? this.o.lookups?.[`${cue.id}:${req.tokenIndex}`] : undefined;
    if (hit) return hit;
    const token = cue?.tokens?.[req.tokenIndex];
    if (!token) throw new Error("no such token");
    return {
      token,
      entries: [{ lemma: token.lemma, ...(token.reading ? { reading: token.reading } : {}), pos: token.pos, senses: [{ gloss: `(fake) ${token.lemma}`, glossLang: req.helpLang, source: "fake" }] }],
      sourceChain: ["dict"], seenCount: 1, examples: [],
    };
  }
  async setWordState(lemmaId: number, state: WordState) {
    this.calls.push({ method: "setWordState", args: [lemmaId, state] });
    this.words.set(lemmaId, state);
    this.emit("vocab.changed", { lemmaIds: [lemmaId], states: { [String(lemmaId)]: state } });
    return { lemmaId, state, updatedAt: new Date().toISOString() };
  }
  async createCard(body: unknown) { this.calls.push({ method: "createCard", args: [body] }); return { id: `card-${this.calls.length}` } as never; }
  async uploadTrack(sessionId: string, body: unknown) { this.calls.push({ method: "uploadTrack", args: [sessionId, body] }); return { trackId: "uploaded" }; }
  async *explain(body: unknown): AsyncGenerator<string, void, undefined> {
    this.calls.push({ method: "explain", args: [body] });
    yield "This line ";
    yield "is explained <b>as text</b>.";
  }
}

/** Synthetic track with `n` cues (stress mode). */
export function makeStressTrack(n: number, lang: Lang = "en"): SubtitleTrack {
  const cues: Cue[] = [];
  for (let i = 0; i < n; i++) {
    const words = ["alpha", "beta", "gamma", "delta", "epsilon"].map((w, k) => `${w}${(i + k) % 17}`);
    let pos = 0;
    const tokens = words.map((w, k) => { const t = { surface: w, lemma: w, pos: "noun", start: pos, end: pos + w.length, isWord: true, lemmaId: (i + k) % 500, state: (["unknown", "learning", "known"] as const)[(i + k) % 3] }; pos += w.length + 1; return t; });
    cues.push({ id: `stress-${i}`, startMs: i * 2500, endMs: i * 2500 + 2200, text: words.join(" "), tokens, translation: `Translation of line ${i}` });
  }
  return { id: "stress", lang, kind: "human", label: `Stress ${n}`, cues };
}
