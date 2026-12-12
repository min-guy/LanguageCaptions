// Fixture generator. Run: node fixtures/generate.mjs  (outputs committed JSON/raw subtitle files)
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import ja from "./_src/ja.mjs";
import ko from "./_src/ko.mjs";
import zh from "./_src/zh.mjs";
import vi from "./_src/vi.mjs";
import de from "./_src/de.mjs";
import ru from "./_src/ru.mjs";

const ROOT = dirname(fileURLToPath(import.meta.url));
const LANGS = [ja, ko, zh, vi, de, ru];
const LANG_IDX = { ja: 1, ko: 2, zh: 3, vi: 4, de: 5, ru: 6 };
const NO_READING = new Set(["de", "ru", "vi"]);
const PUNCT = /^[\p{P}\p{S}]+$/u;
const NO_SPACE_BEFORE = /^[,.?!;:)]+$/;
const NOW = "2026-12-12T09:00:00Z";

const out = (rel, data) => {
  const p = join(ROOT, rel);
  mkdirSync(dirname(p), { recursive: true });
  writeFileSync(p, typeof data === "string" ? data : JSON.stringify(data, null, 2) + "\n");
};
const sp = (s) => s.replaceAll("_", " ");

function parseCue(ep, dsl) {
  const raw = dsl.split(" ");
  const pieces = [];
  for (const r of raw) {
    if (!r) continue;
    if (!r.includes("|") && !PUNCT.test(r.replace(/^\+/, ""))) pieces[pieces.length - 1].s += " " + r; // continuation of a lemma with a space
    else pieces.push({ s: r });
  }
  let text = "";
  const tokens = [];
  for (const { s } of pieces) {
    let glue = false;
    let body = s;
    if (body.startsWith("+")) { glue = true; body = body.slice(1); }
    const f = body.split("|").map(sp);
    const surface = f[0];
    const isWord = !PUNCT.test(surface);
    if (!isWord && NO_SPACE_BEFORE.test(surface)) glue = true;
    if (ep.spacing === "none") glue = true;
    if (text && !glue) text += " ";
    const start = text.length;
    text += surface;
    const t = { surface, lemma: isWord ? f[1] : surface, pos: "punct", start, end: text.length, isWord };
    if (isWord) {
      const lex = ep.lex[t.lemma];
      if (!lex) throw new Error(`${ep.lang}: lemma missing from lex: ${t.lemma} (in ${dsl})`);
      t.pos = lex[0];
      let reading, infl;
      if (NO_READING.has(ep.lang)) infl = f[2]; else { reading = f[2]; infl = f[3]; }
      if (reading) t.reading = reading;
      if (infl) t.inflection = infl;
    }
    tokens.push(t);
  }
  return { text, tokens };
}

function buildEpisode(ep) {
  const lemmaIds = {};
  Object.keys(ep.lex).forEach((l, i) => (lemmaIds[l] = LANG_IDX[ep.lang] * 1000 + i + 1));
  const cues = ep.cues.map(([translation, dsl], k) => {
    const { text, tokens } = parseCue(ep, dsl);
    const startMs = 1000 + k * 3500;
    const endMs = startMs + Math.min(3200, 1800 + text.length * 80);
    for (const t of tokens) {
      if (!t.isWord) continue;
      t.lemmaId = lemmaIds[t.lemma];
      t.state = ep.lex[t.lemma][0] === "propn" ? "ignored" : ep.known.includes(t.lemma) ? "known" : ep.learning.includes(t.lemma) ? "learning" : "unknown";
    }
    const cue = { id: `${ep.lang}-ep1-c${String(k + 1).padStart(2, "0")}`, startMs, endMs, text, tokens, translation };
    if (ep.wordTimings) {
      const span = (endMs - startMs - 200) / text.length;
      cue.words = tokens.flatMap((t, i) => t.isWord ? [{ startMs: Math.round(startMs + 100 + t.start * span), endMs: Math.round(startMs + 100 + t.end * span), i }] : []);
    }
    return cue;
  });
  const media = { ...ep.media, durationMs: cues[cues.length - 1].endMs + 4000 };
  const track = { id: `${ep.lang}-ep1-t1`, lang: ep.lang, kind: ep.trackKind, label: ep.trackLabel, cues };
  return { ep, cues, media, track, lemmaIds };
}

// ---- raw subtitle writers
const pad = (n, w = 2) => String(n).padStart(w, "0");
const ts = (ms, sep) => `${pad(Math.floor(ms / 3600000))}:${pad(Math.floor(ms / 60000) % 60)}:${pad(Math.floor(ms / 1000) % 60)}${sep}${pad(ms % 1000, 3)}`;
const assTs = (ms) => `${Math.floor(ms / 3600000)}:${pad(Math.floor(ms / 60000) % 60)}:${pad(Math.floor(ms / 1000) % 60)}.${pad(Math.floor((ms % 1000) / 10))}`;
function rawSubtitle(fmt, cues, lang) {
  if (fmt === "srt") return cues.map((c, i) => `${i + 1}\n${ts(c.startMs, ",")} --> ${ts(c.endMs, ",")}\n${c.text}\n`).join("\n");
  if (fmt === "vtt") return "WEBVTT\nKind: captions\nLanguage: " + lang + "\n\n" + cues.map((c) => `${c.id}\n${ts(c.startMs, ".")} --> ${ts(c.endMs, ".")}\n${c.text}\n`).join("\n");
  if (fmt === "ass") {
    return `[Script Info]\nTitle: Sample (${lang})\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Noto Sans CJK SC,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,30,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n` +
      cues.map((c) => `Dialogue: 0,${assTs(c.startMs)},${assTs(c.endMs)},Default,,0,0,0,,${c.text}`).join("\n") + "\n";
  }
  if (fmt === "json3") {
    return JSON.stringify({ wireMagic: "pb3", pens: [{}], events: cues.map((c) => ({ tStartMs: c.startMs, dDurationMs: c.endMs - c.startMs, segs: c.tokens.filter((t) => t.isWord).map((t, i, a) => ({ utf8: i === 0 ? t.surface : " " + t.surface, ...(i ? { tOffsetMs: Math.round(((c.endMs - c.startMs) * i) / a.length) } : {}) })).concat([{ utf8: c.tokens.filter((t) => !t.isWord).map((t) => t.surface).join("") }]).filter((s) => s.utf8) })) }, null, 2) + "\n";
  }
  throw new Error(fmt);
}
const EXT = { srt: "srt", vtt: "vtt", ass: "ass", json3: "json3" };

// ---- build
const eps = LANGS.map(buildEpisode);
const wordsByLang = {};
const seen = {}; // `${lang}:${lemma}` -> [{cue, media}]
for (const e of eps) for (const c of e.cues) for (const t of c.tokens) if (t.isWord) {
  const k = `${e.ep.lang}:${t.lemma}`;
  (seen[k] ||= []).includes(c) || seen[k].push(c);
}

for (const e of eps) {
  const { ep, cues, media, track } = e;
  const dir = `episodes/${ep.lang}`;
  out(`${dir}/media.json`, media);
  out(`${dir}/track.json`, track);
  out(`${dir}/subtitle.${EXT[ep.format]}`, rawSubtitle(ep.format, cues, ep.lang));
  const lookups = {};
  for (const c of cues) c.tokens.forEach((t, i) => {
    if (!t.isWord) return;
    const lex = ep.lex[t.lemma];
    const cs = seen[`${ep.lang}:${t.lemma}`];
    const entry = { lemma: t.lemma, pos: lex[0], freqRank: 20 + (e.lemmaIds[t.lemma] % 1000) * 9, senses: [
      { gloss: lex[1], glossLang: "en", source: "mock-dict" },
      { gloss: lex[2], glossLang: ep.helpOther, source: "mock-dict" },
    ] };
    if (t.reading && t.surface === t.lemma) entry.reading = t.reading;
    const ordered = [c, ...cs.filter((x) => x !== c)].slice(0, 3);
    lookups[`${c.id}:${i}`] = {
      token: t, entries: [entry], sourceChain: ["dict"],
      seenCount: cs.length * 3 + 1,
      examples: ordered.map((x) => ({ cueText: x.text, mediaTitle: media.title, mediaId: media.mediaId, startMs: x.startMs })),
    };
  });
  out(`${dir}/lookups.json`, lookups);
}

// ---- comprehension, media library
const comp = (e) => {
  const words = e.cues.flatMap((c) => c.tokens.filter((t) => t.isWord));
  const known = words.filter((t) => t.state === "known" || t.state === "ignored").length;
  const unk = new Set(words.filter((t) => t.state === "unknown" || t.state === "learning").map((t) => t.lemma));
  return { score: Math.round((known / words.length) * 100) / 100, knownTokens: known, totalTokens: words.length, unknownLemmas: unk.size, computedAt: NOW };
};
const library = eps.map((e, i) => ({
  media: e.media, lang: e.ep.lang, addedAt: `2026-12-0${i + 1}T18:00:00Z`, lastPositionMs: i === 0 ? 12000 : 0,
  ...(e.media.source === "local" ? { localPath: `/home/user/Videos/${e.media.mediaId}.mp4` } : {}),
  comprehension: comp(e),
}));
library.push({ media: { mediaId: "ja-ep2", source: "local", title: "Sample: Rainy Day (no subtitles yet)", episode: "S1E2", durationMs: 1420000 }, lang: "ja", addedAt: "2026-12-08T20:00:00Z", lastPositionMs: 0, localPath: "/home/user/Videos/ja-ep2.mkv", comprehension: { score: 0.62, knownTokens: 5200, totalTokens: 8400, unknownLemmas: 410, computedAt: NOW } });
out("media.json", { items: library, total: library.length });
out("media-details.json", Object.fromEntries(eps.map((e, i) => [e.media.mediaId, { media: e.media, lang: e.ep.lang, addedAt: library[i].addedAt, lastPositionMs: library[i].lastPositionMs, ...(library[i].localPath ? { localPath: library[i].localPath } : {}), subOffsetMs: 0, tracks: [e.track], comprehension: library[i].comprehension, aliases: [] }])));

// ---- vocab
const vocab = [];
for (const e of eps) {
  const byLemma = new Map();
  for (const c of e.cues) for (const t of c.tokens) if (t.isWord && !byLemma.has(t.lemma)) byLemma.set(t.lemma, { t, n: 0 });
  for (const c of e.cues) for (const t of c.tokens) if (t.isWord) byLemma.get(t.lemma).n++;
  let k = 0;
  for (const [lemma, { t, n }] of byLemma) {
    const day = pad((k % 12) + 1);
    vocab.push({ lemmaId: t.lemmaId, lang: e.ep.lang, lemma, ...(t.reading && t.surface === lemma ? { reading: t.reading } : {}), pos: t.pos, state: t.state, seenCount: n * 4 + (k % 5), lookupCount: t.state === "learning" ? 2 + (k % 4) : t.state === "unknown" ? k % 2 : 0, firstSeenAt: `2026-11-${day}T10:00:00Z`, updatedAt: `2026-12-${day}T10:00:00Z` });
    k++;
  }
}
out("vocab.json", { items: vocab, total: vocab.length });

// ---- review cards
const cards = [];
const pick = [[0, 2, "sentence"], [1, 3, "listening"], [2, 7, "word"], [3, 3, "cloze"], [4, 8, "sentence"], [5, 9, "sentence"], [0, 4, "word"], [1, 13, "sentence"]];
for (const [ei, ci, template] of pick) {
  const e = eps[ei], c = e.cues[ci];
  const w = c.tokens.find((t) => t.isWord && t.state === "learning");
  cards.push({ id: `card-${cards.length + 1}`, template, ...(w ? { lemmaId: w.lemmaId } : {}), sentence: c.text, translation: c.translation, audioPath: `fixtures/media/${e.media.mediaId}-${ci + 1}.opus`, imagePath: `fixtures/media/${e.media.mediaId}-${ci + 1}.webp`, media: e.media, startMs: c.startMs, endMs: c.endMs });
}
out("review.json", cards);

// ---- hardware, models, settings, jobs, stats, offline
const hardware = { machineId: "mock-machine-0001", os: "linux", gpu: { vendor: "NVIDIA", name: "NVIDIA GeForce (mock, 4 GB)", vramTotalGb: 4, vramFreeGb: 3.5, driver: "570.00", cudaUsable: true, computeCapability: "7.5" }, ramTotalGb: 16, ramAvailableGb: 11.2, ramBudgetGb: 10, cpuCores: 8, avx2: true, avx512: false, diskFreeGb: 240, profile: "low", benchmark: { whisperSmallSec: 4.2, llmTokensPerSec: 38 }, detectedAt: NOW };
out("hardware.json", hardware);

const M = (id, kind, backend, sizeGb, langs, requires, quality, speedHint, label, avail, installed = false, selected = false) => ({
  entry: { id, kind, backend, file: { url: `https://models.example.test/${id}`, sha256: "0".repeat(64), sizeGb }, langs, requires, quality, ...(speedHint ? { speedHint } : {}), label },
  availability: avail, installed, selected,
});
const ALL = ["ja", "ko", "zh", "vi", "de", "ru", "en"];
const models = [
  M("asr-whisper-large-v3-turbo-int8", "asr", "faster_whisper", 1.6, ALL, { weightsGb: 1.6, kvGbPer4kCtx: 0.2, minVramGbFullGpu: 2.5, cpuOffload: true, needsCuda: false }, 4, { fullGpuTps: 12, offloadTps: 2 }, "Whisper large-v3-turbo (int8)", { status: "recommended", recommended: true, placement: "gpu" }, true, true),
  M("asr-whisper-large-v3-int8", "asr", "faster_whisper", 3.1, ALL, { weightsGb: 3.1, kvGbPer4kCtx: 0.3, minVramGbFullGpu: 3.4, cpuOffload: true, needsCuda: false }, 5, { fullGpuTps: 6, offloadTps: 1 }, "Whisper large-v3 (int8)", { status: "full_gpu", recommended: false, placement: "gpu" }),
  M("asr-whisper-large-v3-fp16", "asr", "faster_whisper", 6.2, ALL, { weightsGb: 6.2, kvGbPer4kCtx: 0.3, minVramGbFullGpu: 5, cpuOffload: false, needsCuda: true }, 5, { fullGpuTps: 10 }, "Whisper large-v3 (fp16)", { status: "unavailable", recommended: false, reason: "Needs 5 GB VRAM; this device has 4 GB VRAM and this model cannot offload to CPU", placement: "none" }),
  M("asr-whisper-small-int8", "asr", "faster_whisper", 0.5, ALL, { weightsGb: 0.5, minVramGbFullGpu: 1, cpuOffload: true, needsCuda: false }, 2, { fullGpuTps: 25, offloadTps: 8 }, "Whisper small (int8)", { status: "full_gpu", recommended: false, placement: "gpu" }, true),
  M("mt-nllb-600m-int8", "mt", "ctranslate2", 0.9, ALL, { weightsGb: 0.9, minVramGbFullGpu: 1, cpuOffload: true, needsCuda: false }, 3, { fullGpuTps: 80, offloadTps: 20 }, "NLLB-200 600M (int8)", { status: "recommended", recommended: true, placement: "gpu" }, true, true),
  M("mt-nllb-1.3b-int8", "mt", "ctranslate2", 1.7, ALL, { weightsGb: 1.7, minVramGbFullGpu: 2, cpuOffload: true, needsCuda: false }, 4, { fullGpuTps: 45, offloadTps: 10 }, "NLLB-200 1.3B (int8)", { status: "full_gpu", recommended: false, placement: "gpu" }),
  M("mt-nllb-3.3b-int8", "mt", "ctranslate2", 4.0, ALL, { weightsGb: 4.0, minVramGbFullGpu: 5, cpuOffload: true, needsCuda: false }, 5, { fullGpuTps: 20, offloadTps: 4 }, "NLLB-200 3.3B (int8)", { status: "slower", recommended: false, reason: "Fits only with CPU offload", estimatedTps: 4, placement: "cpu_offload" }),
  M("llm-qwen-4b-q4", "llm", "llamacpp", 2.6, ALL, { weightsGb: 2.6, kvGbPer4kCtx: 0.4, minVramGbFullGpu: 3.2, cpuOffload: true, needsCuda: false }, 3, { fullGpuTps: 38, offloadTps: 9 }, "Qwen 4B (Q4)", { status: "recommended", recommended: true, placement: "gpu", estimatedTps: 38 }, true, true),
  M("llm-qwen-8b-q4", "llm", "llamacpp", 5.0, ALL, { weightsGb: 5.0, kvGbPer4kCtx: 0.5, minVramGbFullGpu: 6, cpuOffload: true, needsCuda: false }, 4, { fullGpuTps: 40, offloadTps: 6 }, "Qwen 8B (Q4)", { status: "slower", recommended: false, reason: "Fits only with CPU offload; ~6 tokens/s", estimatedTps: 6, placement: "cpu_offload" }),
  M("llm-qwen-14b-q4", "llm", "llamacpp", 9.0, ALL, { weightsGb: 9.0, kvGbPer4kCtx: 0.8, minVramGbFullGpu: 11, cpuOffload: true, needsCuda: false }, 4, { fullGpuTps: 30, offloadTps: 2 }, "Qwen 14B (Q4)", { status: "slower", recommended: false, reason: "Very slow with CPU offload (~2 tokens/s); batch-only use suggested", estimatedTps: 2, placement: "cpu_offload" }),
  M("llm-qwen-32b-q4", "llm", "llamacpp", 19, ALL, { weightsGb: 19, kvGbPer4kCtx: 1.5, minVramGbFullGpu: 24, cpuOffload: true, needsCuda: false }, 5, { fullGpuTps: 20, offloadTps: 1 }, "Qwen 32B (Q4)", { status: "unavailable", recommended: false, reason: "Needs 19 GB; this device has 4 GB VRAM + 10 GB usable RAM", placement: "none" }),
  M("ocr-rapidocr", "ocr", "rapidocr", 0.1, ["ja", "ko", "zh", "vi", "de", "ru", "en"], { weightsGb: 0.1, cpuOffload: true, needsCuda: false }, 3, undefined, "RapidOCR", { status: "recommended", recommended: true, placement: "cpu" }, true, true),
  M("asset-dict-ja-jmdict", "asset", "none", 0.05, ["ja"], { weightsGb: 0.05 }, 3, undefined, "JMdict (ja)", { status: "recommended", recommended: true, placement: "cpu" }, true),
  M("asset-spacy-de-core-news-lg", "asset", "none", 0.55, ["de"], { weightsGb: 0.55 }, 3, undefined, "spaCy de_core_news_lg", { status: "recommended", recommended: true, placement: "cpu" }, false),
];
models.find((m) => m.entry.id === "asr-whisper-large-v3-int8").downloadJobId = "job-model-1";
out("models.json", { models, hardware });

out("settings.json", { helpLang: "en", targetLangs: ["ja", "ko", "zh", "vi", "de", "ru"], offlineMode: false, user: { theme: "system", panelWidthPx: 380, translationDisplay: "show", autoPauseOnHover: false, fontScale: 1 }, device: { selectedModels: { asr: "asr-whisper-large-v3-turbo-int8", mt: "mt-nllb-600m-int8", llm: "llm-qwen-4b-q4", ocr: "ocr-rapidocr" }, modelsDir: "~/.local/share/lla/models", mediaDir: "~/Videos/lla" } });

out("jobs.json", { jobs: [
  { id: "job-model-1", kind: "model_download", status: "running", progress: 0.42, message: "Downloading asr-whisper-large-v3-int8", payload: { modelId: "asr-whisper-large-v3-int8" }, createdAt: "2026-12-12T08:50:00Z", updatedAt: NOW },
  { id: "job-import-1", kind: "import", mediaId: "ja-ep2", status: "done", progress: 1, message: "Imported", createdAt: "2026-12-08T20:00:00Z", updatedAt: "2026-12-08T20:02:10Z" },
  { id: "job-whisper-1", kind: "transcribe", mediaId: "ja-ep2", status: "queued", progress: 0, message: "Waiting for GPU", createdAt: "2026-12-12T08:55:00Z", updatedAt: "2026-12-12T08:55:00Z" },
  { id: "job-dl-1", kind: "download", status: "failed", progress: 0.1, error: "HTTP 403 from stream host", message: "Download failed", payload: { strategy: "url" }, createdAt: "2026-12-11T19:00:00Z", updatedAt: "2026-12-11T19:00:12Z" },
] });

const days = Array.from({ length: 14 }, (_, i) => ({ date: `2026-11-${pad(29 + i > 30 ? 29 + i - 30 : 29 + i)}`, watchedMs: ((i * 7919) % 50) * 60000 + 600000, lookups: (i * 13) % 31 + 2, reviews: (i * 11) % 40, newWords: (i * 5) % 15 }));
days.forEach((d, i) => { if (i >= 2) d.date = `2026-12-${pad(i - 1)}`; });
out("stats.json", { days, totals: { knownWords: vocab.filter((v) => v.state === "known").length + 1840, learningWords: vocab.filter((v) => v.state === "learning").length + 312, cards: 486, watchedMs: days.reduce((a, d) => a + d.watchedMs, 0) + 90000000, reviewStreakDays: 9 } });

const assetIds = models.filter((m) => m.entry.kind !== "llm" || m.selected).map((m) => m.entry.id);
out("offline.json", { offlineMode: false, fullyOffline: false,
  assets: models.filter((m) => m.selected || m.installed || m.entry.kind === "asset").map((m) => ({ id: m.entry.id, kind: m.entry.kind, installed: m.installed, sizeGb: m.entry.file.sizeGb })),
  features: [
    { feature: "lookup.ja", available: true }, { feature: "translate.local", available: true }, { feature: "asr.local", available: true },
    { feature: "ocr.local", available: true }, { feature: "tokenize.de", available: false, missingAssets: ["asset-spacy-de-core-news-lg"] },
  ] });
console.log("fixtures generated:", eps.map((e) => `${e.ep.lang}:${e.cues.length}`).join(" "));
