import type { EngineClient } from "@lla/engine-client";
import { useEffect, useState } from "react";
import { request } from "../ui/bg.js";
import { connectTab } from "../ui/tabSession.js";

interface IngestResult { ok: boolean; error?: string; jobId?: string; paused?: boolean }

/** 5F: "Save for offline" (yt-dlp by page URL) with a quality picker and live job progress. */
export function SaveOffline({ client, mediaId, tabId }: { client: EngineClient; pageUrl: string; mediaId: string; tabId?: number }) {
  const [open, setOpen] = useState(false);
  const [quality, setQuality] = useState("720");
  const [job, setJob] = useState<{ id: string; status: string; progress?: number; message?: string; error?: string } | null>(null);
  const [error, setError] = useState("");
  const [fallback, setFallback] = useState(false);
  const [fetchPct, setFetchPct] = useState<number | null>(null);
  const [resumed, setResumed] = useState(false);
  const inBrowser = async () => {
    setError(""); setJob(null); setFetchPct(0);
    finished(await request<IngestResult>("download.ingest", { tabId, mediaId }));
  };
  const finished = (r: IngestResult | null) => {
    setFetchPct(null);
    if (!r?.ok || !r.jobId) { setError(r?.error ?? "In-browser download failed"); return; }
    setJob({ id: r.jobId, status: "queued" });
  };
  // A12.3 D4: captured URL expired / refused (403/410…) → fetch the segments inside the page instead
  useEffect(() => {
    if (job?.status === "failed" && fallback) { setFallback(false); void inBrowser(); }
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => (tabId === undefined ? undefined : connectTab(tabId, (type, payload) => {
    const p = payload as { done: number; total: number } | undefined;
    if ((type === "ingest.progress" || type === "ingest.resuming") && p) {
      if (type === "ingest.resuming") { setError(""); setJob(null); setResumed(true); }
      setFetchPct(Math.round((100 * p.done) / p.total));
    }
    if (type === "ingest.finished") finished(payload as IngestResult);
  })), [tabId]);
  useEffect(() => client.on("job.progress", (p) => {
    if (job && p.id === job.id) setJob({ id: p.id, status: p.status, progress: p.progress, message: p.message ?? undefined, error: p.error?.replace(/^\w+: /, "") ?? undefined });
  }), [client, job]);
  const start = async () => {
    setError("");
    try {
      const plan = await request<{ ok: boolean; error?: string; strategy?: string; pageUrl?: string; streamUrl?: string; headers?: Record<string, string> }>("download.plan", { tabId });
      if (!plan?.ok) { setError(plan?.error ?? "Can't save this video"); return; }
      const body = { strategy: plan.strategy, pageUrl: plan.pageUrl, quality, mediaId, ...(plan.streamUrl ? { streamUrl: plan.streamUrl, headers: plan.headers ?? {} } : {}) };
      const r = await client.request<{ jobId: string }>("POST", "/downloads", { body });
      setJob({ id: r.jobId, status: "queued" });
      setFallback(plan.strategy === "captured" && /\.m3u8/i.test(plan.streamUrl ?? ""));
    } catch (e) { setError((e as Error).message); }
  };
  if (!open && fetchPct === null && !job && !error) return <button onClick={() => setOpen(true)} title="Download this video for offline study">Save video for offline study</button>;
  return (
    <span className="lla-save" role="dialog" aria-label="Save for offline">
      {fetchPct !== null ? <span>{resumed ? "Resuming the unfinished save" : "Fetching in the page"}… {fetchPct}%</span> : job ? (
        <span>{job.status === "done" ? "Saved ✓ (open it in the desktop app)" : job.status === "waiting_network" ? "Waiting for network…" : job.status === "failed" ? `Failed: ${job.error ?? job.message ?? ""}` : `${Math.round((job.progress ?? 0) * 100)}% ${job.message ?? ""}`}</span>
      ) : (
        <>
          <select aria-label="Quality" value={quality} onChange={(e) => setQuality(e.target.value)}>
            {["360", "480", "720", "1080", "best"].map((q) => <option key={q} value={q}>{q === "best" ? "Best" : `${q}p`}</option>)}
          </select>
          <button onClick={() => void start()}>Download</button>
          <button onClick={() => void inBrowser()} title="Fetch the stream's segments inside the page (for sites that block other downloaders)">In-browser</button>
          <button onClick={() => setOpen(false)}>Cancel</button>
        </>
      )}
      {error && <span className="lla-error">{error}</span>}
    </span>
  );
}
