import { runIngest } from "../../download/fetcher.js";
import type { ContentContext } from "../index.js";

function b64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** 6J strategy 3 (any frame): fetch the stream's segments here — same cookies/origin/referer as the player. */
export default function ingestModule(ctx: ContentContext): void {
  ctx.onMessage((type, payload) => {
    if (type !== "ingest.run") return undefined;
    const { url, token } = payload as { url: string; token: string };
    void runIngest(url, {
      fetchText: async (u) => { const r = await fetch(u, { credentials: "include" }); if (!r.ok) throw new Error(`${r.status}`); return r.text(); },
      fetchBytes: async (u, range) => {
        const r = await fetch(u, { credentials: "include", ...(range ? { headers: { Range: `bytes=${range.offset}-${range.offset + range.length - 1}` } } : {}) });
        if (!r.ok) throw new Error(`${r.status}`);
        return r.arrayBuffer();
      },
      begin: async (info) => {
        const r = (await ctx.send("ingest.begin", { token, ...info })) as { ok: boolean; ingestId?: string; error?: string };
        if (!r?.ok || !r.ingestId) throw new Error(r?.error ?? "engine unavailable");
        return r.ingestId;
      },
      put: async (id, index, data) => {
        const r = (await ctx.send("ingest.segment", { token, ingestId: id, index, dataB64: b64(data) })) as { ok: boolean; error?: string };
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
