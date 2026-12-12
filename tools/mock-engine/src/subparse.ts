import type { Cue } from "@lla/shared-types";

const TIME = /(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})/;
const toMs = (m: RegExpMatchArray) => (+(m[1] ?? 0) * 3600 + +m[2]! * 60 + +m[3]!) * 1000 + +m[4]!.padEnd(3, "0");

/** Minimal SRT/VTT parser used only to give uploaded tracks some cues. The real parser is workstream 2D. */
export function miniParse(body: string, idPrefix: string): Cue[] {
  const cues: Cue[] = [];
  for (const block of body.replace(/^﻿/, "").replace(/\r/g, "").split(/\n{2,}/)) {
    const lines = block.split("\n");
    const li = lines.findIndex((l) => l.includes("-->"));
    if (li < 0) continue;
    const [a, b] = lines[li]!.split("-->").map((s) => s.trim().match(TIME));
    if (!a || !b) continue;
    const text = lines.slice(li + 1).join("\n").replace(/<[^>]+>/g, "").trim();
    if (text) cues.push({ id: `${idPrefix}-c${String(cues.length + 1).padStart(3, "0")}`, startMs: toMs(a), endMs: toMs(b), text });
  }
  return cues;
}
