/**
 * A site's own stream proxy: `https://site/api/hls?url=<the video host's address>&ref=<referrer>`. Seen on
 * tsukuyomi.tv: the proxy sent ~8 KB/s (85 s for a 668 KB piece the host sends in 0.5 s), so its player, and a
 * capture of it, ran slower than real time. The host only wants the referrer, which a page can't set but the engine
 * can, so such a stream is saved by the engine (same rule as engine/app/media/downloads.py unwrap_proxy).
 */
const INNER_KEYS = ["url", "u", "src", "link", "file", "target", "stream"];

export function proxiedStream(url: string): string | null {
  let u: URL;
  try { u = new URL(url); } catch { return null; }
  for (const [k, v] of u.searchParams) {
    if (!INNER_KEYS.includes(k.toLowerCase()) || !/^https?:\/\/[^/?#]+\.[^/?#]+/i.test(v)) continue;
    try { if (new URL(v).hostname !== u.hostname) return v; } catch { /* not a URL */ }
  }
  return null;
}
