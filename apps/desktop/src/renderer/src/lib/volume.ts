/** App volume: one level for every sound the app plays (line audio, card audio, the player's video), separate
 * from the system volume, so other apps and browser tabs are not affected. Stored in localStorage; applied to
 * each <audio>/<video> as it starts, and a media element's own volume control updates the app level too. */
const KEY = "lla.volume";
const listeners = new Set<(v: number) => void>();

export function getVolume(): number {
  const v = Number(localStorage.getItem(KEY) ?? "1");
  return Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 1;
}

export function setVolume(v: number): void {
  const x = Math.min(1, Math.max(0, v));
  localStorage.setItem(KEY, String(x));
  for (const el of document.querySelectorAll<HTMLMediaElement>("audio, video")) if (Math.abs(el.volume - x) > 0.001) el.volume = x;
  for (const l of listeners) l(x);
}

export function onVolume(l: (v: number) => void): () => void { listeners.add(l); return () => { listeners.delete(l); }; }

let installed = false;
/** Media events don't bubble, but they can be caught on the way down (capture). */
export function installVolume(doc: Document = document): void {
  if (installed) return;
  installed = true;
  const apply = (e: Event) => { const el = e.target; if (el instanceof HTMLMediaElement) { const v = getVolume(); if (Math.abs(el.volume - v) > 0.001) el.volume = v; } };
  doc.addEventListener("loadedmetadata", apply, true);
  doc.addEventListener("play", apply, true);
  doc.addEventListener("volumechange", (e) => {
    const el = e.target;
    if (el instanceof HTMLMediaElement && Math.abs(el.volume - getVolume()) > 0.001) setVolume(el.volume);
  }, true);
}
