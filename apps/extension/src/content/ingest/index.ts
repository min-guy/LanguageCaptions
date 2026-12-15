import { toBase64 } from "../../shared/base64.js";
import { pickStream, runIngest } from "../../download/fetcher.js";
import type { ContentContext } from "../index.js";

/** 6J strategy 3 (any frame): fetch the stream's segments here — same cookies/origin/referer as the player. */
export default function ingestModule(ctx: ContentContext): void {
  const fetchText = async (u: string) => { const r = await fetch(u, { credentials: "include" }); if (!r.ok) throw new Error(`${r.status}`); return r.text(); };
  ctx.onMessage((type, payload) => {
    if (type === "stream.pick") return pickStream((payload as { urls: string[] }).urls ?? [], fetchText).then((r) => r ?? {});
    if (type !== "ingest.run") return undefined;
    const { url, token } = payload as { url: string; token: string };
    void runIngest(url, {
      fetchText,
      fetchBytes: async (u, range) => {
        const r = await fetch(u, { credentials: "include", ...(range ? { headers: { Range: `bytes=${range.offset}-${range.offset + range.length - 1}` } } : {}) });
        if (!r.ok) throw new Error(`${r.status}`);
        return r.arrayBuffer();
      },
      begin: async (info) => {
        const r = (await ctx.send("ingest.begin", { token, ...info })) as { ok: boolean; ingestId?: string; received?: Record<string, number[]>; tracks?: Record<string, string>; error?: string };
        if (!r?.ok || !r.ingestId) throw new Error(r?.error ?? "engine unavailable");
        return { ingestId: r.ingestId, ...(r.received ? { received: r.received } : {}), ...(r.tracks ? { tracks: r.tracks } : {}) };
      },
      put: async (id, index, data, track) => {
        const r = (await ctx.send("ingest.segment", { token, ingestId: id, index, dataB64: toBase64(data), ...(track ? { track } : {}) })) as { ok: boolean; error?: string };
        if (!r?.ok) throw new Error(r?.error ?? "segment upload failed");
      },
      end: async (id, ok) => (await ctx.send("ingest.end", { token, ingestId: id, ok })) as { jobId: string; mediaId: string } | null,
      progress: (done, total) => void ctx.send("ingest.progress", { token, done, total }),
    })
      .then((r) => ctx.send("ingest.done", { token, ok: true, ...r }))
      .catch((e: Error) => ctx.send("ingest.done", { token, ok: false, error: e.message }));
    return { ok: true };
  });
}
