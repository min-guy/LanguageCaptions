/** Training helpers shared by the Review and Practice screens: engine shapes (local, not in the contract) and
 * dictation checking. */

export interface LineHit {
  lineId: number; mediaId: string; mediaTitle: string; episode?: string | null; lang: string; text: string;
  startMs: number; endMs: number; translation?: string | null;
  /** Engine path of the line's audio (cut from the local video); null for streamed videos. */
  audioPath?: string | null;
}
export interface AlmostItem extends LineHit {
  word: { lemmaId: number; lemma: string; reading?: string | null; freqRank?: number | null; occurrences: number; start?: number; end?: number };
}
/** The word blanked out for a listening gap-fill: [start, end) in `text`. */
export interface Gap { start: number; end: number; answer: string; lemma: string; lemmaId?: number | null; pos?: string; options?: string[] }
export interface DictationItem { id: string; text: string; translation?: string | null; audioPath: string; mediaId?: string | null; mediaTitle?: string; startMs: number; endMs: number; gap?: Gap | null;
  /** The line's words in order (word bank), and a few words that are not in it. */
  tiles?: string[] | null; extraTiles?: string[] | null }

/** Word-bank tiles for a line: its words (from the engine, else split on spaces) and distractors, shuffled. */
export function bankTiles(item: DictationItem, rnd: () => number = Math.random): string[] {
  const words = item.tiles?.length ? item.tiles : item.text.split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w));
  const all = [...words, ...(item.extraTiles ?? [])];
  for (let i = all.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [all[i], all[j]] = [all[j]!, all[i]!]; }
  return all;
}

/** A gap answer is right when it is the word as heard, or its dictionary form (ignoring case, punctuation and
 * width); `close` when only one character is off. */
export function checkGap(gap: Gap, typed: string): { correct: boolean; close: boolean; dictionaryForm: boolean } {
  const t = normalize(typed);
  const want = normalize(gap.answer);
  if (t && t === want) return { correct: true, close: false, dictionaryForm: false };
  if (t && t === normalize(gap.lemma)) return { correct: true, close: false, dictionaryForm: true };
  return { correct: false, close: !!t && editDistance(t, want) === 1, dictionaryForm: false };
}

function editDistance(a: string, b: string): number {
  const x = [...a], y = [...b];
  let prev = Array.from({ length: y.length + 1 }, (_, j) => j);
  for (let i = 1; i <= x.length; i++) {
    const cur = [i];
    for (let j = 1; j <= y.length; j++) cur[j] = Math.min(prev[j]! + 1, cur[j - 1]! + 1, prev[j - 1]! + (x[i - 1] === y[j - 1] ? 0 : 1));
    prev = cur;
  }
  return prev[y.length]!;
}
export interface Goal {
  target: number; points: number; met: boolean; streakDays: number;
  today: Record<string, number>; pointsPer: Record<string, number>; days: { date: string; points: number }[];
}

/** Text as compared in dictation: NFKC, lower case, no punctuation, no spaces (spaces vary in CJK and are not
 * what the drill is about). */
export function normalize(s: string): string {
  return [...s.normalize("NFKC").toLowerCase()].filter((c) => /[\p{L}\p{N}]/u.test(c)).join("");
}

export interface DictationResult {
  /** 0–1: share of the expected characters typed, in order. */
  score: number;
  correct: boolean;
  /** The expected line split into runs that were typed (ok) or missed. */
  parts: { text: string; ok: boolean }[];
}

/** Compare what was typed with the line (longest common subsequence over the meaningful characters). */
export function checkDictation(expected: string, typed: string): DictationResult {
  const want = [...expected];
  const keep = want.map((c) => normalize(c));
  const a = keep.filter(Boolean);
  const b = [...normalize(typed)];
  const n = a.length, m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i]![j] = a[i] === b[j] ? dp[i + 1]![j + 1]! + 1 : Math.max(dp[i + 1]![j]!, dp[i]![j + 1]!);
  const hit = new Array<boolean>(n).fill(false);
  for (let i = 0, j = 0; i < n && j < m;) {
    if (a[i] === b[j]) { hit[i] = true; i++; j++; } else if (dp[i + 1]![j]! >= dp[i]![j + 1]!) i++; else j++;
  }
  const parts: { text: string; ok: boolean }[] = [];
  let k = 0;
  want.forEach((c, i) => {
    const ok = keep[i] ? hit[k++]! : true; // punctuation and spaces never count as missed
    const last = parts.at(-1);
    if (last && last.ok === ok) last.text += c; else parts.push({ text: c, ok });
  });
  const matched = hit.filter(Boolean).length;
  const score = n ? matched / Math.max(n, m) : 1;
  return { score, correct: n > 0 && matched === n && m === n, parts };
}

/** A rating suggestion from a dictation score. */
export function suggestRating(r: DictationResult): "again" | "hard" | "good" | "easy" {
  return r.correct ? "good" : r.score >= 0.8 ? "hard" : "again";
}
