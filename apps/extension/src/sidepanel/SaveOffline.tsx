import type { EngineClient } from "@lla/engine-client";
import { useEffect, useState } from "react";
import { request } from "../ui/bg.js";

/** 5F: "Save for offline" (yt-dlp by page URL) with a quality picker and live job progress. */
export function SaveOffline({ client, mediaId, tabId }: { client: EngineClient; pageUrl: string; mediaId: string; tabId?: number }) {
  const [open, setOpen] = useState(false);
  const [quality, setQuality] = useState("720");
  const [job, setJob] = useState<{ id: string; status: string; progress?: number; message?: string } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => client.on("job.progress", (p) => {
    if (job && p.id === job.id) setJob({ id: p.id, status: p.status, progress: p.progress, message: p.message ?? undefined });
  }), [client, job]);
  const start = async () => {
    setError("");
    try {
      const plan = await request<{ ok: boolean; error?: string; strategy?: string; pageUrl?: string; streamUrl?: string; headers?: Record<string, string> }>("download.plan", { tabId });
      if (!plan?.ok) { setError(plan?.error ?? "Can't save this video"); return; }
      const body = { strategy: plan.strategy, pageUrl: plan.pageUrl, quality, mediaId, ...(plan.streamUrl ? { streamUrl: plan.streamUrl, headers: plan.headers ?? {} } : {}) };
      const r = await client.request<{ jobId: string }>("POST", "/downloads", { body });
      setJob({ id: r.jobId, status: "queued" });
    } catch (e) { setError((e as Error).message); }
  };
  if (!open) return <button onClick={() => setOpen(true)} title="Download this video for offline study">Save</button>;
  return (
    <span className="lla-save" role="dialog" aria-label="Save for offline">
      {job ? (
        <span>{job.status === "done" ? "Saved ✓ (open it in the desktop app)" : job.status === "waiting_network" ? "Waiting for network…" : job.status === "failed" ? `Failed: ${job.message ?? ""}` : `${Math.round((job.progress ?? 0) * 100)}% ${job.message ?? ""}`}</span>
      ) : (
        <>
          <select aria-label="Quality" value={quality} onChange={(e) => setQuality(e.target.value)}>
            {["360", "480", "720", "1080", "best"].map((q) => <option key={q} value={q}>{q === "best" ? "Best" : `${q}p`}</option>)}
          </select>
          <button onClick={() => void start()}>Download</button>
          <button onClick={() => setOpen(false)}>Cancel</button>
        </>
      )}
      {error && <span className="lla-error">{error}</span>}
    </span>
  );
}
