/** 6B: subtitle renditions in HLS/DASH manifests; segmented WebVTT stitching with de-duplication. */

export interface SubtitleRendition { url: string; lang?: string; name?: string; isDefault: boolean; format: "hls-vtt" | "vtt" | "ttml" }

const abs = (u: string, base: string): string => { try { return new URL(u, base).toString(); } catch { return u; } };
const attr = (line: string, key: string): string | undefined => {
  const m = new RegExp(`${key}=("([^"]*)"|[^,]*)`).exec(line);
  return m ? (m[2] ?? m[1]) : undefined;
};

export function hlsSubtitleRenditions(master: string, baseUrl: string): SubtitleRendition[] {
  const out: SubtitleRendition[] = [];
  for (const line of master.split(/\r?\n/)) {
    if (!line.startsWith("#EXT-X-MEDIA:") || attr(line, "TYPE") !== "SUBTITLES") continue;
    const uri = attr(line, "URI");
    if (!uri) continue;
    const lang = attr(line, "LANGUAGE");
    const name = attr(line, "NAME");
    out.push({ url: abs(uri, baseUrl), ...(lang ? { lang } : {}), ...(name ? { name } : {}), isDefault: attr(line, "DEFAULT") === "YES", format: "hls-vtt" });
  }
  return out;
}

export function hlsSegments(playlist: string, baseUrl: string): string[] {
  return playlist.split(/\r?\n/).map((l) => l.trim()).filter((l) => l && !l.startsWith("#")).map((l) => abs(l, baseUrl));
}

export function dashSubtitleRenditions(mpd: string, baseUrl: string): SubtitleRendition[] {
  const out: SubtitleRendition[] = [];
  const sets = mpd.match(/<AdaptationSet[\s\S]*?<\/AdaptationSet>/g) ?? [];
  for (const set of sets) {
    const head = /<AdaptationSet[^>]*>/.exec(set)?.[0] ?? "";
    const mime = /mimeType="([^"]+)"/.exec(set)?.[1] ?? "";
    const isText = /contentType="text"/.test(head) || /^text\/|ttml|vtt/.test(mime);
    if (!isText) continue;
    const lang = /lang="([^"]+)"/.exec(head)?.[1];
    const base = /<BaseURL>([^<]+)<\/BaseURL>/.exec(set)?.[1];
    if (!base) continue; // segmented text in DASH: not supported (rare for subtitles)
    out.push({ url: abs(base.trim(), baseUrl), ...(lang ? { lang } : {}), isDefault: false, format: /ttml|xml/.test(mime) ? "ttml" : "vtt" });
  }
  return out;
}

const TS = /(\d+:)?(\d{1,2}):(\d{2})\.(\d{3})/;
const toMs = (t: string): number => {
  const m = TS.exec(t);
  if (!m) return 0;
  return (m[1] ? parseInt(m[1], 10) * 3_600_000 : 0) + parseInt(m[2]!, 10) * 60_000 + parseInt(m[3]!, 10) * 1000 + parseInt(m[4]!, 10);
};
const fmt = (ms: number): string => {
  const h = Math.floor(ms / 3_600_000), m = Math.floor(ms / 60_000) % 60, s = Math.floor(ms / 1000) % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(Math.round(ms % 1000)).padStart(3, "0")}`;
};

/**
 * Stitch WebVTT segments into one file. X-TIMESTAMP-MAP offsets are applied relative to the smallest MPEGTS
 * value (segments that all share one map keep their times). Identical cues repeated across segment
 * boundaries are merged.
 */
export function stitchVtt(segments: string[]): string {
  type C = { start: number; end: number; text: string };
  const parsed: { mpegts?: number; local: number; cues: C[] }[] = [];
  for (const seg of segments) {
    const map = /X-TIMESTAMP-MAP=([^\r\n]+)/.exec(seg)?.[1] ?? "";
    const mpegts = /MPEGTS:(\d+)/.exec(map)?.[1];
    const local = /LOCAL:([\d:.]+)/.exec(map)?.[1];
    const cues: C[] = [];
    for (const block of seg.split(/\r?\n\r?\n/)) {
      const lines = block.split(/\r?\n/);
      const ti = lines.findIndex((l) => l.includes("-->"));
      if (ti < 0) continue;
      const [a, b] = lines[ti]!.split("-->");
      const text = lines.slice(ti + 1).join("\n").trim();
      if (text) cues.push({ start: toMs(a!), end: toMs(b!), text });
    }
    parsed.push({ ...(mpegts ? { mpegts: parseInt(mpegts, 10) } : {}), local: local ? toMs(local) : 0, cues });
  }
  const ts = parsed.map((p) => p.mpegts).filter((x): x is number => x !== undefined);
  const base = ts.length ? Math.min(...ts) : 0;
  const varies = new Set(ts).size > 1;
  const all: C[] = [];
  for (const p of parsed) {
    const shift = varies && p.mpegts !== undefined ? (p.mpegts - base) / 90 - p.local : 0;
    for (const c of p.cues) all.push({ start: c.start + shift, end: c.end + shift, text: c.text });
  }
  all.sort((x, y) => x.start - y.start || x.end - y.end);
  const merged: C[] = [];
  for (const c of all) {
    let prev: C | undefined;
    for (let i = merged.length - 1; i >= 0 && i >= merged.length - 8; i--) {
      const m = merged[i]!;
      if (m.text === c.text && c.start <= m.end + 40 && c.start >= m.start - 40) { prev = m; break; }
    }
    if (prev) { prev.end = Math.max(prev.end, c.end); continue; }
    merged.push({ ...c });
  }
  return ["WEBVTT", "", ...merged.flatMap((c) => [`${fmt(c.start)} --> ${fmt(c.end)}`, c.text, ""])].join("\n");
}

/** Fetch + stitch one HLS subtitle rendition (runs inside the frame, with the page's origin). */
export async function fetchHlsRendition(r: SubtitleRendition, fetcher: (url: string) => Promise<string>, maxSegments = 4000): Promise<string> {
  const playlist = await fetcher(r.url);
  const segs = hlsSegments(playlist, r.url).slice(0, maxSegments);
  const bodies: string[] = [];
  for (let i = 0; i < segs.length; i += 8) {
    bodies.push(...(await Promise.all(segs.slice(i, i + 8).map((u) => fetcher(u).catch(() => "")))));
  }
  return stitchVtt(bodies);
}
