import type { Card, Job, MediaDetail, MediaSummary, ModelInfo, OfflineStatus, Settings, StatsResponse, SubtitleTrack, VocabItem, WsServerEvent } from "@lla/shared-types";
import { LEARNING_LANGS, loadEpisode, readFixture } from "./fixtures.js";

export interface Session { id: string; mediaId: string; helpLang: string; timeMs: number; rate: number; paused: boolean; extraTracks: SubtitleTrack[] }
export type Emit = (ev: WsServerEvent, sessionId?: string) => void;

/** Features -> assets required (not expressible in the offline fixture itself). */
const FEATURE_ASSETS: Record<string, string[]> = { "tokenize.de": ["asset-spacy-de-core-news-lg"] };

export interface StateOptions { jobTickMs: number }

export class MockState {
  episodes = new Map<string, ReturnType<typeof loadEpisode>>();
  details = new Map<string, MediaDetail>();
  library: MediaSummary[] = readFixture("media.json").items;
  vocab = new Map<number, VocabItem>();
  cards: Card[] = readFixture("review.json");
  queue: Card[] = [];
  jobs: Job[] = readFixture("jobs.json").jobs;
  models: ModelInfo[] = readFixture("models.json").models;
  hardware = readFixture("hardware.json");
  settings: Settings = readFixture("settings.json");
  stats: StatsResponse = readFixture("stats.json");
  offlineBase: OfflineStatus = readFixture("offline.json");
  sessions = new Map<string, Session>();
  tokens = new Set<string>(["mock-token-dev"]);
  startedAt = Date.now();
  counters = { session: 0, job: 0, media: 0, card: 0, track: 0 };
  /** Debug counters for WS traffic (GET /api/v1/_mock/stats). */
  traffic = { pcmChunks: 0, pcmBytes: 0, ocrFrames: 0, ocrBytes: 0, ingestSegments: 0, ingestBytes: 0, playbackEvents: 0 };
  private timers = new Set<NodeJS.Timeout>();
  emit: Emit = () => {};

  constructor(public opts: StateOptions) {
    for (const lang of LEARNING_LANGS) {
      const ep = loadEpisode(lang);
      this.episodes.set(lang, ep);
    }
    const details = readFixture<Record<string, MediaDetail>>("media-details.json");
    for (const [id, d] of Object.entries(details)) this.details.set(id, d);
    for (const v of readFixture("vocab.json").items as VocabItem[]) this.vocab.set(v.lemmaId, v);
    this.queue = this.cards.slice(0, 6).map((c) => structuredClone(c));
  }

  close(): void { for (const t of this.timers) clearInterval(t); this.timers.clear(); }
  nextId(kind: keyof MockState["counters"], prefix: string): string { return `${prefix}-${++this.counters[kind]}`; }

  tracksFor(session: Session): SubtitleTrack[] {
    const d = this.details.get(session.mediaId);
    return structuredClone([...(d?.tracks ?? []), ...session.extraTracks]);
  }

  setWordState(lemmaId: number, state: VocabItem["state"]): VocabItem | undefined {
    const v = this.vocab.get(lemmaId);
    if (!v) return undefined;
    v.state = state;
    v.updatedAt = new Date().toISOString();
    const patch = (t: { lemmaId?: number; state?: string }) => { if (t.lemmaId === lemmaId) t.state = state; };
    for (const d of this.details.values()) for (const tr of d.tracks) for (const c of tr.cues ?? []) c.tokens?.forEach(patch);
    for (const ep of this.episodes.values()) {
      for (const c of ep.track.cues) c.tokens.forEach(patch);
      for (const l of Object.values(ep.lookups)) patch(l.token);
    }
    return v;
  }

  /** Run a fake job: progress ticks to 1 then calls onDone. `autoTick:false` leaves progress to the caller (ingest). */
  startJob(kind: string, extra: Partial<Job> = {}, onDone?: () => void, autoTick = true): Job {
    const now = new Date().toISOString();
    const job: Job = { id: this.nextId("job", "job-mock"), kind, status: "queued", progress: 0, createdAt: now, updatedAt: now, ...extra };
    this.jobs.unshift(job);
    this.emit({ type: "job.progress", payload: structuredClone(job) });
    if (!autoTick) return job;
    const timer = setInterval(() => {
      job.status = "running";
      job.progress = Math.min(1, Math.round((job.progress + 0.25) * 100) / 100);
      job.updatedAt = new Date().toISOString();
      if (job.progress >= 1) {
        job.status = "done";
        job.message = "Done";
        clearInterval(timer); this.timers.delete(timer);
        onDone?.();
      }
      this.emit({ type: "job.progress", payload: structuredClone(job) });
    }, this.opts.jobTickMs);
    this.timers.add(timer);
    return job;
  }

  finishJob(job: Job, onDone?: () => void): void {
    job.status = "done"; job.progress = 1; job.updatedAt = new Date().toISOString();
    onDone?.();
    this.emit({ type: "job.progress", payload: structuredClone(job) });
  }

  offlineStatus(): OfflineStatus {
    const installed = new Map(this.models.map((m) => [m.entry.id, m.installed]));
    const assets = this.offlineBase.assets.map((a) => ({ ...a, installed: installed.get(a.id) ?? a.installed }));
    const isInst = (id: string) => assets.find((a) => a.id === id)?.installed ?? false;
    const features = this.offlineBase.features.map((f) => {
      const missing = (FEATURE_ASSETS[f.feature] ?? []).filter((id) => !isInst(id));
      return { feature: f.feature, available: missing.length === 0, ...(missing.length ? { missingAssets: missing } : {}) };
    });
    return { offlineMode: this.settings.offlineMode ?? false, assets, features, fullyOffline: assets.every((a) => a.installed) };
  }
}
