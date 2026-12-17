import type { EngineClient } from "@lla/engine-client";
import { useEffect, useState, useSyncExternalStore } from "react";
import { request } from "../ui/bg.js";
import { connectTab } from "../ui/tabSession.js";
import { METHOD_LABEL, methodsFor, runChain, type HostOffer, type Method, type Outcome } from "./downloadChain.js";

interface IngestResult { ok: boolean; error?: string; jobId?: string; paused?: boolean }

export interface SaveState {
  busy: boolean;
  step: { method: Method; i: number; n: number } | null;
  job: { id: string; status: string; progress?: number; message?: string; error?: string } | null;
  error: string;
  fetchPct: number | null;
  resumed: boolean;
  capturing: boolean;
  hostStage: string | null;
  savedWith: Method | null;
}
const IDLE: SaveState = { busy: false, step: null, job: null, error: "", fetchPct: null, resumed: false, capturing: false, hostStage: null, savedWith: null };
const cleanError = (e?: string | null) => e?.replace(/^\w+: /, "") ?? undefined;
type Bg = <T>(type: string, payload?: unknown) => Promise<T>;

/**
 * One tab's save, kept for as long as the panel page is open: the panel redraws its menu whenever the page's
 * session changes (a player frame reloading shows "No video" for a moment), and a save running in the component
 * was lost with it (2026-12-16: the file was saved, the panel never said so). The view below only shows this.
 */
export class SaveController {
  state: SaveState = IDLE;
  private listeners = new Set<() => void>();
  private client: EngineClient | null = null;
  private offJobs: (() => void) | null = null;
  private waiters = new Map<string, (r: { ok: boolean; error?: string }) => void>();
  private bg: Bg;

  constructor(private tabId: number, bg: Bg = request as Bg, connect: typeof connectTab = connectTab, private pollMs = 3000) {
    this.bg = bg;
    connect(tabId, (type, payload) => this.onTabEvent(type, payload));
  }

  subscribe = (f: () => void) => { this.listeners.add(f); return () => { this.listeners.delete(f); }; };
  private set(p: Partial<SaveState>) { this.state = { ...this.state, ...p }; this.listeners.forEach((f) => f()); }
  reset() { if (!this.state.busy) this.set(IDLE); }

  /** The engine connection (a new one after the engine restarts). */
  useClient(c: EngineClient) {
    if (c === this.client) return;
    this.offJobs?.();
    this.client = c;
    this.offJobs = c.on("job.progress", (p) => {
      this.settle(p.id, p.status, cleanError(p.error) ?? p.message ?? undefined);
      if (this.state.job?.id === p.id) this.set({ job: { id: p.id, status: p.status, progress: p.progress, ...(p.message ? { message: p.message } : {}), ...(p.error ? { error: cleanError(p.error)! } : {}) } });
    });
  }

  private onTabEvent(type: string, payload: unknown) {
    const p = payload as { done: number; total: number; capture?: boolean } | undefined;
    if ((type === "ingest.progress" || type === "ingest.resuming") && p) {
      if (type === "ingest.resuming") this.set({ error: "", job: null, resumed: true });
      this.set({ capturing: !!p.capture, fetchPct: Math.round((100 * p.done) / p.total) });
    }
    if (type === "ingest.finished" && !this.state.busy) { // a save the page continued by itself (resumed)
      const r = payload as IngestResult | null;
      this.set({ fetchPct: null, capturing: false, ...(r?.ok && r.jobId ? { job: { id: r.jobId, status: "queued" } } : { error: r?.error ?? "In-browser download failed" }) });
    }
    if (type === "hostdl.progress") { const h = payload as { stage: string; pct?: number }; this.set({ hostStage: h.pct !== undefined ? `${h.stage}… ${h.pct}%` : `${h.stage}…` }); }
  }

  private settle(id: string, status: string, err?: string) {
    const w = this.waiters.get(id);
    if (!w || (status !== "done" && status !== "failed")) return;
    this.waiters.delete(id);
    w(status === "done" ? { ok: true } : { ok: false, error: err ?? "failed" });
  }
  /** An engine job's end: from its progress events, and every few seconds from the job list (an event can be missed). */
  private waitJob = (id: string) => new Promise<{ ok: boolean; error?: string }>((resolve) => {
    this.set({ job: { id, status: "queued" } });
    this.waiters.set(id, resolve);
    const poll = setInterval(() => {
      if (!this.waiters.has(id)) { clearInterval(poll); return; }
      void this.client?.request<{ jobs: { id: string; status: string; error?: string; message?: string }[] }>("GET", "/jobs").then((r) => {
        const j = r.jobs.find((x) => String(x.id) === id);
        if (j) this.settle(id, j.status, cleanError(j.error) ?? j.message);
      }).catch(() => undefined);
    }, this.pollMs);
  });

  private run = async (m: Method, opts: { quality: string; mediaId: string }): Promise<Outcome> => {
    this.set({ job: null, hostStage: null, fetchPct: null });
    const asOutcome = (r: IngestResult | null, fallback: string): Outcome =>
      r?.ok && r.jobId ? { kind: "job", jobId: r.jobId } : r?.paused ? { kind: "stop", error: r.error ?? "Paused." } : { kind: "failed", error: r?.error ?? fallback };
    if (m === "original" || m === "button") {
      this.set({ hostStage: m === "original" ? "Asking the host for the file" : "Looking for the download button" });
      const r = await this.bg<IngestResult>("hostdl.start", { tabId: this.tabId });
      this.set({ hostStage: null });
      return asOutcome(r, "The site's download failed");
    }
    if (m === "engine") {
      const plan = await this.bg<{ ok: boolean; error?: string; drm?: boolean; strategy?: string; pageUrl?: string; streamUrl?: string; headers?: Record<string, string>; title?: string; subtitles?: unknown[] }>("download.plan", { tabId: this.tabId });
      if (!plan?.ok) return plan?.drm ? { kind: "stop", error: plan.error ?? "This video is DRM-protected; it can't be saved." } : { kind: "failed", error: plan?.error ?? "Can't save this video" };
      if (!this.client) return { kind: "failed", error: "The engine isn't connected." };
      const body = { strategy: plan.strategy, pageUrl: plan.pageUrl, quality: opts.quality, mediaId: opts.mediaId, ...(plan.title ? { title: plan.title } : {}), ...(plan.subtitles?.length ? { subtitles: plan.subtitles } : {}), ...(plan.streamUrl ? { streamUrl: plan.streamUrl, headers: plan.headers ?? {} } : {}) };
      const r = await this.client.request<{ jobId: string }>("POST", "/downloads", { body });
      return { kind: "job", jobId: r.jobId };
    }
    this.set({ fetchPct: 0 });
    const r = await this.bg<IngestResult>("download.ingest", { tabId: this.tabId, mediaId: opts.mediaId, direct: false });
    this.set({ fetchPct: null, capturing: false });
    return asOutcome(r, "In-browser download failed");
  };

  /** Download: every way, easiest first. In-browser: `only: ["inBrowser"]`. */
  async save(opts: { quality: string; mediaId: string; only?: Method[] }) {
    if (this.state.busy) return;
    this.set({ ...IDLE, busy: true });
    let methods = opts.only;
    if (!methods) {
      const offer = await this.bg<HostOffer | null>("hostdl.available", { tabId: this.tabId }).catch(() => null);
      methods = methodsFor(offer ?? null);
    }
    const r = await runChain(methods, { run: (m) => this.run(m, opts), waitJob: this.waitJob, onMethod: (method, i, n) => this.set({ step: { method, i, n } }) });
    this.set({ busy: false, step: null, hostStage: null, fetchPct: null, capturing: false,
      ...(r.ok ? { savedWith: r.method, job: { id: r.jobId, status: "done" }, error: "" } : { job: null, error: r.error }) });
  }
}

const controllers = new Map<number, SaveController>();
export function saveController(tabId: number): SaveController {
  let c = controllers.get(tabId);
  if (!c) { c = new SaveController(tabId); controllers.set(tabId, c); }
  return c;
}
const noSubscribe = () => () => undefined;

/**
 * 5F: "Save for offline". Download tries every way, easiest first, until one works (downloadChain.ts); In-browser
 * saves inside the page only. Live progress of whichever way is running.
 */
export function SaveOffline({ client, mediaId, tabId }: { client: EngineClient; pageUrl: string; mediaId: string; tabId?: number }) {
  const [open, setOpen] = useState(false);
  const [quality, setQuality] = useState("720");
  const ctl = tabId === undefined ? null : saveController(tabId);
  useEffect(() => { ctl?.useClient(client); }, [ctl, client]);
  const s = useSyncExternalStore(ctl?.subscribe ?? noSubscribe, () => ctl?.state ?? IDLE);
  if (!ctl) return null;
  const active = s.busy || s.fetchPct !== null || s.hostStage !== null || !!s.job || !!s.error;
  if (!open && !active) return <button onClick={() => setOpen(true)} title="Download this video for offline study">Save video for offline study</button>;
  const { job } = s;
  return (
    <span className="lla-save" role="dialog" aria-label="Save for offline">
      {s.step && s.step.n > 1 && <span className="lla-step">Trying {METHOD_LABEL[s.step.method]} ({s.step.i + 1} of {s.step.n})</span>}
      {s.hostStage !== null ? <span>{s.hostStage}</span> : s.fetchPct !== null ? <span>{s.capturing ? "Saving from the player (it plays muted and fast; keep this tab open)" : s.resumed ? "Resuming the unfinished save" : "Fetching in the page"}… {s.fetchPct}%</span> : job ? (
        <span>{job.status === "done" ? `Saved ✓${s.savedWith && s.savedWith !== "engine" ? ` (${METHOD_LABEL[s.savedWith]})` : ""} (open it in the desktop app)` : job.status === "waiting_network" ? "Waiting for network…" : job.status === "failed" ? (s.busy ? "That didn't work; trying the next way…" : `Failed: ${job.error ?? job.message ?? ""}`) : `${Math.round((job.progress ?? 0) * 100)}% ${job.message ?? ""}`}</span>
      ) : s.busy ? <span>Starting…</span> : (
        <>
          <select aria-label="Quality" value={quality} onChange={(e) => setQuality(e.target.value)}>
            {["360", "480", "720", "1080", "best"].map((q) => <option key={q} value={q}>{q === "best" ? "Best" : `${q}p`}</option>)}
          </select>
          <button onClick={() => void ctl.save({ quality, mediaId })} title="Tries every way, easiest first: the host's original file, a direct download, the site's download button, then saving in the page">Download</button>
          <button onClick={() => void ctl.save({ quality, mediaId, only: ["inBrowser"] })} title="Save inside the page, for sites that block other downloaders: from the page's own player or by fetching the stream with the page's cookies (keep the tab open)">In-browser</button>
          <button onClick={() => setOpen(false)}>Cancel</button>
        </>
      )}
      {!s.busy && (job?.status === "done" || s.error) && <button onClick={() => { ctl.reset(); setOpen(true); }}>Save again</button>}
      {s.error && <span className="lla-error">{s.error}</span>}
    </span>
  );
}
