# Production Plan — Immersion Language Learning App (working title)

> **Status:** v3.3 (2026-12-12). Personal project. Technical concerns in §A12. **Offline capability matrix in §A13.** Parallel-work rules and conflict-free file ownership audited.
> **Dev machine:** CachyOS · NVIDIA GPU **4 GB VRAM** · **16 GB RAM** (+32 GB swap, which is not counted for models) · Windows later.
> **Languages:** ja, ko, zh, vi, de, ru (learning) · help/definition language any of these + English (**default English**).
> **Core decisions:**
> - Chromium **extension** (primary browser: **Brave**) + Electron **desktop app** + local Python **engine**.
> - Subtitles in a **side panel, never on the video**.
> - **Offline-first.**
> - **Hardware-aware model selection** that scales from CPU-only to big GPUs.
> - Works on official free sites **and unofficial/pirate streaming sites**, including **downloading their (non-DRM) streams** for offline study and testing; paid DRM sites last.
> - No text-to-speech. No Anki (backlog).

---

## How to use this document

- **Part A (Reference)** is the single source of truth for decisions, architecture, contracts and specs.
- **Part B (Execution)** splits the work into **sequential phases**. Each phase is broken into **workstreams that run in parallel**.
- Each workstream card lists:
  - **Depends on:** which workstreams must be merged first.
  - **Owns:** the folders only this workstream may edit. This prevents merge conflicts.
  - **Read:** the *only* sections of Part A someone needs to read to do the work.
  - **Build:** what to make.
  - **Done when:** acceptance criteria.
- **To hand a workstream to someone (or to an AI agent),** give them:
  1. "How to use this document".
  2. The workstream card.
  3. The Part A sections it lists under **Read**.
  4. The contract files in `packages/shared-types` + `engine/app/contracts`.

  That's all the context they need.

### Working rules for parallel work
1. **Contracts first.** Phase 1 freezes all interfaces (types, API, DB schema, model registry schema) and ships a **mock engine**. After that, UI, engine and extension work proceed independently against the contracts.
2. **Changing a contract** = a separate small PR to `packages/shared-types` / `engine/app/contracts` + bump `CONTRACT_VERSION` + update the mock fixtures. Workstreams never change contracts inside their feature branch.
3. **Branch per workstream:** `ws/<phase><letter>-<slug>` (e.g. `ws/3B-lookup`). Merge into `main` when its "done when" criteria pass.
4. **A phase ends** when all of its required workstreams are merged and the phase's integration check passes. Optional workstreams can trail into the next phase.
5. **Fixtures over live dependencies:** every workstream ships test fixtures (subtitle samples, recorded network responses, mock model outputs) so others can test without a GPU or internet.
6. **No shared "registry" files.** Places where several workstreams would normally edit one file are auto-discovered instead:
   - Engine REST routes: one module per feature in `engine/app/api/routes/<feature>.py`, auto-included.
   - Job kinds: `engine/app/jobs/kinds/<kind>.py`, auto-registered.
   - Pipeline stages: `engine/app/subtitles/stages/<nn>_<stage>.py`, ordered by number.
   - Desktop screens: `apps/desktop/src/screens/<screen>/` with file-based routing.
   - Side panel tabs and modes: `packages/side-panel/src/tabs/<tab>/`, `src/modes/<mode>/`.
   - Offscreen document modules: `apps/extension/src/offscreen/modules/<module>/`.
   - DB migrations: numbered `NNNN_<workstream>_<name>.sql`; new tables need a contract PR (rule 2).
   - Extension manifest permissions are **all declared up front by 2H** (see 2H), so later workstreams never edit the manifest.
7. **Same-phase dependencies use the contract, not the code.** If a workstream needs something another workstream in the *same phase* is building, it codes against the interface stub from 1B / the mock engine and switches to the real thing at the phase's integration check. Cards say this explicitly under **Depends on**.
8. **Handoff brief template** (copy for each person/agent):
   ```
   Workstream: <ID — title>
   Branch: ws/<id>-<slug>     Owns (only edit these): <paths>
   Read: "How to use this document", this card, Part A sections: <list>, contracts in packages/shared-types + engine/app/contracts
   Depends on: <merged workstreams / stubs to code against>
   Done when: <criteria>       Offline requirement: <from §A13>
   ```

---

# PART A — REFERENCE

## A1. Vision and core loop

Watch anything (local files, YouTube, free sites, unofficial streaming sites) while a side panel next to the
video turns every line into something you can understand, save and review. One **vocabulary model** tracks what you
know across everything.

```
Watch ──► Understand ──► Mine ──► Review ──► Watch harder content
          click word      save line    FSRS with the   comprehension score
          explain line    + audio      real clip       ranks your library
```

The video sources are interchangeable. The product is **the panel, the vocabulary model and the learning loop**.

---

## A2. Architecture

```
┌──────── Brave (Chromium) browser ───────────┐      ┌──────── Desktop app (Electron) ────────┐
│ Extension (MV3)                              │      │ Library · Player · Review · Vocab ·     │
│  ├ MAIN-world fetch/XHR hook (every frame)   │      │ Stats · Settings · Setup wizard         │
│  ├ Content scripts: adapters + frame bridge  │      │ Player = <video> + <SidePanel/>         │
│  ├ Side panel page  = <SidePanel/>           │      │ Starts/monitors engine, tray            │
│  ├ Study layout (shadow-DOM <SidePanel/>)    │      └──────────────────┬──────────────────────┘
│  ├ Offscreen doc: tab A/V capture, ring buf, │
│  │   PCM stream, OCR frames, clip encoding   │                         │
│  └ Background worker: routing, engine socket │                         │
└───────────────┬──────────────────────────────┘                         │
                │ native messaging (discovery + pairing, fallback channel) + ws://127.0.0.1:<port> (token auth)
                └───────────────────────┬────────────────────────────────┘
┌───────────────────────────────────────▼───────── Engine (Python) ───────────────────────────────┐
│ api/        FastAPI REST + WebSocket (contracts in engine/app/contracts)                         │
│ hub/        SessionHub: one session per playing video (tab/frame or desktop player)             │
│ subtitles/  parse, clean, detect language, align, auto-sync, media identity                      │
│ langpacks/  ja ko zh vi de ru (+ en for help-language features)                                  │
│ dictionary/ dict.db lookups, resolution chain                                                    │
│ learning/   vocabulary model, comprehension, cards, FSRS                                         │
│ media/      ffmpeg (clips, frames, remux), yt-dlp (save offline)                                 │
│ ai/         hardware probe, model registry, downloader, GPUScheduler, backends:                  │
│             asr (faster-whisper) · mt (CTranslate2 NLLB) · llm (llama.cpp server) · ocr          │
│ jobs/       persistent job queue (process media, pre-translate, transcribe) + progress events    │
│ store/      app.db (SQLite, migrations), media folder, ai_cache                                  │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
                │ optional, LAN only (Phase 8)
        ┌───────▼────────┐
        │ Compute node   │  same engine in "worker mode" on a bigger-GPU machine
        └────────────────┘
```

**Principles**
- **The engine owns all data and logic.** The clients (extension, desktop app) are thin.
- **One `<SidePanel/>` component** with three hosts: browser side panel (or pop-out), in-page study layout, desktop player.
- **The engine is reachable only on 127.0.0.1.** Every request needs a token from a one-time pairing step. Web pages can never talk to it directly, only through the extension's isolated scripts.
- **All page data is untrusted** (especially on unofficial sites). It is sanitized, and the UI never renders it with `innerHTML`.

---

## A3. Contracts (frozen in Phase 1)

All TypeScript types live in `packages/shared-types`; matching Pydantic models live in `engine/app/contracts`. They are generated from **one schema source**: JSON Schema files in `contracts/schema/*.json` → TS types via `json-schema-to-typescript` and Python models via `datamodel-code-generator`.

### A3.1 Core types (abbreviated)
```ts
type Lang = "ja"|"ko"|"zh"|"vi"|"de"|"ru"|"en";
type WordState = "unknown"|"learning"|"known"|"ignored";

interface Token { surface: string; lemma: string; lemmaId?: number; reading?: string;
  pos: string; start: number; end: number; isWord: boolean; state?: WordState;
  inflection?: string; }
interface Cue { id: string; startMs: number; endMs: number; text: string;
  tokens?: Token[]; translation?: string; words?: {startMs:number; endMs:number; i:number}[]; }
interface SubtitleTrack { id: string; lang: Lang|"und"; kind: "human"|"auto"|"whisper"|"mt"|"user_file"|"ocr";
  label?: string; cues?: Cue[]; }
interface MediaRef { mediaId: string; source: "local"|"youtube"|"youtube_saved"|"site"|"generic";
  site?: string; title?: string; episode?: string; url?: string; durationMs?: number; }
interface PlaybackState { sessionId: string; timeMs: number; rate: number; paused: boolean; }
interface LookupResult { token: Token; entries: DictEntry[]; sourceChain: ("dict"|"wiktionary"|"pivot_llm"|"llm")[];
  seenCount: number; examples: {cueText: string; mediaTitle: string; mediaId: string; startMs: number}[]; }
interface DictEntry { lemma: string; reading?: string; pos?: string; freqRank?: number;
  senses: {gloss: string; glossLang: Lang; source: string}[]; }
interface Card { id: string; template: "sentence"|"listening"|"word"|"cloze"; lemmaId?: number;
  sentence: string; translation?: string; audioPath?: string; imagePath?: string;
  media: MediaRef; startMs: number; endMs: number; }
```

### A3.2 Engine API

REST (`/api/v1`):

| Method | Path | Purpose |
|---|---|---|
| POST | `/pair` | Exchange a pairing code for a token |
| GET | `/health`, `/hardware`, `/models` | Status, hardware profile, model registry with availability |
| POST | `/models/{id}/download`, `/models/{id}/select` | Model management |
| POST | `/sessions` | Open a session for a `MediaRef` → `sessionId` |
| POST | `/sessions/{id}/tracks` | Upload raw subtitle data (`{format, lang?, kind, body}`) |
| POST | `/lookup` | `{lang, cueText, tokenIndex, helpLang}` → `LookupResult` |
| POST | `/explain` | `{lang, cueText, helpLang, mode:"explain"\|"ask", question?}` → streamed text |
| PUT | `/words/{lemmaId}` | Set word state |
| POST | `/cards` | Create card (audio/image uploaded as base64 or a path for local media) |
| GET | `/review/next`, POST `/review/{cardId}` | SRS |
| GET | `/media`, `/media/{id}` | Library + comprehension score |
| POST | `/media/import` | Local file path or URL (yt-dlp) |
| GET/PUT | `/settings` | User prefs + device profile |
| GET | `/jobs` | Job queue status |
| GET | `/vocab` | Vocabulary list/filter (Vocabulary screen) |
| GET | `/stats` | Aggregates for the Stats screen |
| POST | `/downloads` | Start a download: `{strategy: "url"\|"captured"\|"ingest", pageUrl?, streamUrl?, headers?, quality?, mediaId?}` → job id |
| POST | `/media/{id}/link` | Link two media items (mirror/online ↔ offline copy) |
| POST | `/sessions/{id}/autosync` | Auto-sync a track against captured audio / Whisper |
| GET | `/offline/status` | Which assets are installed; which features work offline right now (§A13) |
| POST | `/assets/download-all` | Download every asset needed for full offline use |

WebSocket `/ws` events (JSON, `{type, payload}`):
- **Client → engine:** `session.playback` (PlaybackState, ~4 Hz; the panel interpolates between updates), `session.attach`
- **Client → engine (binary/streaming):** `audio.pcm` (16 kHz mono PCM chunks per session, for live ASR, auto-sync and fingerprinting), `ocr.frame` (cropped JPEG/WebP frames), `ingest.segment` (download strategy 3 segments)
- **Engine → client:** `session.tracks` (processed tracks with tokens/translations), `session.cueUpdate` (late translations and live ASR lines), `vocab.changed`, `job.progress`, `models.changed`, `offline.changed`

### A3.3 Interfaces
- `SiteAdapter` / `PlayerAdapter`: §A6.4. `LanguagePack`: §A5.1. `ModelBackend`: §A4.3.
- `PipelineStage` (engine): `run(track, ctx) -> track`. Stages: parse → clean → detect language → tokenize (langpacks) → **vocab annotate** (3C) → translate (4B). Stubs exist from 1B so stages can be built in parallel.
- `OffscreenModule` (extension): `{id, onStart(stream), onMessage(msg), onStop()}`. Modules: `ringbuffer` (5E), `pcm-stream` (5E), `clip` (5E), `ocr-frames` (6G), `fingerprint` (6D).
- `<SidePanel/>` props: `{ session: SessionView, engine: EngineClient, host: "chrome"|"inpage"|"desktop", controls: PlayerControls }`. `PlayerControls = { seek, play, pause, setRate }`, implemented by each host.

### A3.4 Mock engine
`tools/mock-engine` serves every endpoint from fixtures in `fixtures/` (one sample episode per language with tokens, translations and lookups). Every UI/extension workstream develops against it.

---

## A4. Hardware awareness and model scaling

### A4.1 Hardware probe (runs on first launch, on every startup (quick), and from Settings → "Re-detect")
| Signal | How |
|---|---|
| GPU vendor/model, total/free VRAM, driver, CUDA compute capability | NVML (`pynvml`); ROCm (`rocm-smi`) later; fallback `nvidia-smi` |
| CUDA runtime usable | Try importing ctranslate2 with CUDA + a tiny allocation |
| System RAM total/available | `psutil` (**swap ignored** for model budgets: too slow for inference) |
| CPU cores, AVX2/AVX-512 | `psutil`, `cpuinfo` |
| Free disk in the models folder | `shutil.disk_usage` |
| Quick benchmark (first run only, ~30 s) | Whisper small on a 10 s clip, LLM tokens/s on a short prompt |

Result: a `HardwareProfile` saved per device (`device_profile` table, keyed by machine id). User data
(vocabulary, cards) is separate from device settings, so the same library moves between machines.

### A4.2 Profiles and default models

| Profile | Detection rule | ASR default | MT default | LLM default |
|---|---|---|---|---|
| **CPU-only** | No usable GPU | whisper `small` int8 (CPU) | NLLB-600M int8 (CPU) | 1.5–3B Q4 (CPU) |
| **Low** ← *your machine* | VRAM 3–5 GB | `large-v3-turbo` int8 (~1.6 GB) | NLLB-600M int8 GPU (~1 GB) | 4B Q4 GPU (~3 GB) |
| **Mid** | VRAM 6–10 GB | `large-v3` int8 | NLLB-1.3B | 7–9B Q4 |
| **High** | VRAM 11–20 GB | `large-v3` fp16 | NLLB-3.3B, or LLM translation | 12–14B Q4/Q5 |
| **Ultra** | VRAM > 20 GB | `large-v3` fp16 | LLM translation (best quality) | 27–32B Q4 |

The profile only picks **defaults**. Every model in the registry can be picked if it's runnable.

### A4.3 Model registry (`engine/app/ai/registry.yaml`)
```yaml
- id: llm-qwen-7b-q4            # example ids; exact models chosen in spike 0E
  kind: llm                     # asr | mt | llm | ocr | asset (dictionaries, spaCy models, VnCoreNLP, fonts)
  backend: llamacpp             # faster_whisper | ctranslate2 | llamacpp | rapidocr | none (plain asset)
  file: {url: ..., sha256: ..., size_gb: 4.7}
  langs: [ja, ko, zh, vi, de, ru, en]
  requires: {weights_gb: 4.7, kv_gb_per_4k_ctx: 0.5, min_vram_gb_full_gpu: 6, cpu_offload: true}
  quality: 3   # 1..5, from spike benchmarks
  speed_hint: {full_gpu_tps: 40, offload_tps: 6}
```
`ModelBackend` interface: `load(spec, placement) / unload() / run(job) / estimate(spec, hw) -> Availability`.

### A4.4 Availability rules (how options get greyed out)
For each model, compare its needs with the free VRAM (minus 0.5 GB reserved for the desktop) and **RAM budget = total RAM − 6 GB** (room for OS + browser + app):

| Status | Rule | UI |
|---|---|---|
| ✅ **Recommended** | The profile default | Normal + "Recommended" badge |
| ✅ **Runs fully on GPU** | weights + KV cache ≤ free VRAM | Normal |
| ⚠️ **Runs, slower** | Fits only with CPU offload: weights ≤ VRAM + RAM budget | Selectable, amber badge, estimated speed ("~6 tokens/s") |
| ⛔ **Not available** | Doesn't fit even with offload, needs CUDA you don't have, or not downloaded and disk too small | **Greyed out**, reason on hover: "Needs 19 GB; this device has 4 GB VRAM + 10 GB usable RAM" |

**Your machine (4 GB VRAM, 16 GB RAM → 10 GB RAM budget):**
- 4B models: full GPU, recommended.
- 7–9B: "runs, slower" (CPU offload).
- 12–14B: "runs, slower" (offload, very slow; batch-only use suggested).
- 27–32B: greyed out.
- Whisper `large-v3` fp16: greyed out (needs ~5 GB VRAM). `large-v3` int8 and turbo: available.

Other rules:
- Features never disappear because of hardware. They fall back to a smaller model and show which one is in use.
- If the hardware changes (new GPU, different device), the app shows: "New hardware detected. Apply recommended models for High profile?"
- **GPUScheduler** keeps the sum of loaded models within the VRAM budget, evicting the least recently used. On High/Ultra profiles, several models stay loaded at once.

---

## A5. Language engine

### A5.1 `LanguagePack` (Python)
```python
class LanguagePack(Protocol):
    code: str
    def tokenize(self, text: str) -> list[Token]: ...
    def reading(self, tok: Token) -> str | None: ...
    def inflection_note(self, tok: Token, help_lang: str) -> str | None: ...
    def normalize(self, text: str) -> str: ...
    def group(self, tokens: list[Token]) -> list[Token]: ...   # multi-token units
```
No language-specific branches outside `engine/app/langpacks/<code>/`. Each pack comes with `tests/gold.jsonl` (50+ real subtitle lines with expected tokens/lemmas).

### A5.2 Per-language toolkit
| Lang | Tokenizer/morphology | Reading aid | Language-specific challenges |
|---|---|---|---|
| ja | SudachiPy (mode C lookup, A split) | Furigana; pitch accent later | No spaces, conjugation chains, kana/kanji spelling variants |
| ko | Kiwi (kiwipiepy) | Revised Romanization | Stem + ending split, speech levels |
| zh | jieba / pkuseg | pypinyin, zhuyin | OpenCC Simplified⇄Traditional; user merge/split overrides |
| vi | VnCoreNLP RDRSegmenter (default), underthesea fallback | Hán-Việt (optional) | Spaces separate syllables, not words; NFC tone marks |
| de | spaCy `de_core_news_lg` | Gender/article coloring | Separable verbs (`svp`), compound splitting |
| ru | pymorphy3 + spaCy `ru_core_news_lg` | Stress marks | Case/aspect notes, ё/е, aspect pairs |

### A5.3 Dictionary resolution chain (offline)
1. Direct bilingual dictionary (target → help language).
2. Wiktionary in the help language (kaikki.org extracts).
3. English-pivot gloss translated by the LLM using the sentence as context.
4. LLM contextual definition (cached).

Sources: JMdict, KANJIDIC2, CC-CEDICT, HanDeDict, KRDict (downloaded data), Wiktionary (kaikki), OpenSubtitles frequency lists → `dict.db`.

---

## A6. Video sources and site support

### A6.1 Source order
1. **Local files** (desktop player; fully offline).
2. **YouTube** (extension; plus "Save for offline" via yt-dlp).
3. **Unofficial / pirate streaming sites** (K-dramas, C-dramas, anime, movies), plus **free official sites** (Bilibili, ARD/ZDF Mediathek, Niconico, Rutube/VK Video).
4. **Paid DRM sites** (Viki, Netflix): last, optional, use Brave's built-in Widevine.

### A6.2 Four detection tiers (tried in order, can be combined)
| Tier | Method | Accuracy |
|---|---|---|
| 1. Site / player adapters | Known subtitle URLs, formats and player APIs | Exact |
| 2. Generic detection | Any `<video>` + subtitle-like network responses + `<track>`/`textTracks` + DOM caption elements | Exact |
| 3. Bring your own subtitles | Drop a file, or search the local subtitle folder; auto-sync to the video | Exact after sync |
| 4. Machine subtitles | **Live Whisper** on tab audio (target language) and/or **OCR of burned-in subtitles** | Approximate |

### A6.3 Unofficial streaming sites: what's different and how we handle it
| Characteristic | Handling |
|---|---|
| **Video lives in a cross-origin iframe** (a third-party embed host), often nested 2–3 levels deep | Content + MAIN-world scripts injected in **all frames** (`all_frames`, `match_origin_as_fallback`, `<all_urls>`). A **frame bridge** routes messages: video frame ↔ background worker (by `frameId`) ↔ top frame / side panel. The adapter runs where the `<video>` is; the layout code runs in the top frame. |
| **The same few embed players everywhere** (JW Player, Video.js, Plyr, hls.js/dash.js, ArtPlayer, DPlayer, Clappr, custom HLS) | **Player adapters** instead of site adapters: one adapter per player library covers hundreds of sites. They read tracks from the player API/config (`jwplayer().getPlaylist()[i].tracks`, `player.textTracks()`, HLS `#EXT-X-MEDIA:TYPE=SUBTITLES` playlists) |
| **Subtitles inside HLS/DASH manifests** (segmented WebVTT) | The fetch hook catches the `.m3u8`/`.mpd`. Subtitle playlists are parsed, then all segments fetched (from the frame, so cookies/referer match) and stitched |
| **Burned-in subtitles** (usually English) | (a) Target-language lines from **live/batch Whisper on tab audio**. (b) Optional **OCR** of the burned-in English line (bottom-of-frame crop via tabCapture video → RapidOCR (PP-OCRv5, CPU)) used as the *translation* track. (c) Optional **blur mask** over the burned-in subtitle area, so you aren't tempted to read English (a mask, not a subtitle). |
| **No subtitles at all** | Tier 4 Whisper. A track is built during the first watch, cached, and reused next time (media identity below) |
| **Ads: pre-rolls, popups, overlay video ads, fake players** | **Main-video heuristic:** largest visible `<video>` + longest duration + has audio + not an ad-player class. Ignore videos under 90 s while a longer one exists. Re-check on `loadedmetadata`. User can click "This is the video" in the panel. Ad blocking comes from **Brave Shields** (§A6.7). |
| **Many mirror domains / changing URLs** | **Media identity:** `mediaId` = hash of (normalized title + season/episode parsed from page title/URL), confirmed by an **audio fingerprint** (Chromaprint/`fpcalc` on the first 2 min of tab audio). The same episode on another mirror reuses cached tracks, translations, cards and progress. You can also manually "link to existing media". |
| **Anti-devtools / anti-iframe scripts, sandboxed iframes** | MAIN-world hook installed at `document_start` before site scripts run; avoid detectable globals (wrap in closures, keep native `toString`). Fallback: Tier 3/4 always work because tabCapture doesn't depend on the page. |
| **Hostile pages (malware, crypto miners, redirects)** | Use a **separate Brave profile** for these sites (Shields aggressive, only this extension installed). The extension never trusts page data (sanitized, size-limited). The engine accepts only extension-origin requests with a token. |
| **Fullscreen hijacking** | The study layout uses **browser-window fullscreen** (`chrome.windows.update`, §A12.1 E11) and top-frame CSS that enlarges the iframe element to the left area. The site's own fullscreen button is intercepted per player adapter and redirected to the study layout. |

### A6.4 Adapter interfaces
```ts
interface PlayerAdapter {             // runs in the frame that contains the <video>
  id: string;                         // "jwplayer" | "videojs" | "plyr" | "hlsjs" | "html5" ...
  detect(doc: Document): HTMLVideoElement | null;
  tracks(): Promise<SubtitleTrack[]>; // from player API / manifests / captured responses
  hideNativeSubtitles(): void;
  controls: PlayerControls;           // seek/play/pause/rate on this player
  interceptFullscreen?(onRequest: () => void): void;
}
interface SiteAdapter {               // runs in the top frame; optional, for known sites
  matches(url: URL): boolean;
  media(): Partial<MediaRef>;         // title/episode parsing
  studyLayout?(): LayoutSpec;         // CSS selectors for the player container / iframe
  preferredPlayer?: string;
}
```
Resolution: `SiteAdapter` (if a site matches) + the best `PlayerAdapter` detected in the video's frame + the generic network capture, merged and deduplicated by the engine.

### A6.5 "Save for offline" / stream downloader (all non-DRM sites, including unofficial ones)

**Purpose:**
- Study episodes offline with exact audio clips and screenshots in the desktop player.
- Build a **local test corpus** of real-world streams (players, HLS variants, hardsubs) for regression-testing adapters, OCR, Whisper and media identity without depending on live sites.

**Scope:**
- Any stream the browser can play *without DRM*: progressive MP4/WebM, HLS (including standard **AES-128 / SAMPLE-AES with a key from the manifest**, which is normal HLS encryption, not DRM), DASH without Widevine.
- **Widevine/PlayReady-protected streams are out of scope.** The downloader detects EME sessions and disables itself on those pages.

**Three download strategies, tried in order:**

| # | Strategy | When | How |
|---|---|---|---|
| 1 | **yt-dlp by page URL** | YouTube and any site yt-dlp has an extractor for | `yt-dlp` with subtitles (`--write-subs --sub-langs all`), best quality ≤ user cap |
| 2 | **yt-dlp/ffmpeg by captured stream URL** | Embed hosts and unofficial sites (the common case) | The extension already sees the `.m3u8`/`.mpd`/`.mp4` request (capture layer). It records the **exact request headers** the player used (`Referer`, `Origin`, `User-Agent`, cookies via `chrome.webRequest.onSendHeaders` with `extraHeaders` + `chrome.cookies`). The engine runs `yt-dlp --referer … --add-header …` (or `ffmpeg -headers … -i <m3u8> -c copy`) with those headers. |
| 3 | **In-browser segment fetch** | Hosts that bind tokens to the browser session, rotate short-lived URLs, or disguise segments (e.g. `.ts` served as `.png`/`.jpg` with junk prefix bytes) | The extension fetches segments **from inside the video's frame** (same cookies, origin, referer), with concurrency limits and retries, and streams them to the engine (`/media/ingest` WebSocket). The engine strips known prefixes (detects the MPEG-TS sync byte `0x47` / fMP4 `ftyp`/`moof` boxes), decrypts AES-128 with the manifest key, and remuxes with ffmpeg. |

**Details:**
- **Quality picker:** read variants from the master playlist; default = highest ≤ a user cap (e.g. 720p to save disk).
- **Subtitles:** all captured subtitle tracks (and HLS subtitle renditions) are saved next to the video. If there are none, a Whisper job is queued automatically after download.
- **Linking:** the download is linked to the online media item through **media identity** (A6.3), so progress, tracks and cards carry over between online and offline.
- **Jobs:** resumable (segment manifest saved in the job payload), pausable, max N parallel downloads; progress in the panel + desktop library.
- **UI:** panel ⚙ → "Save for offline" (shows detected streams + strategy + quality), plus a "Download" button in the desktop app for pasted URLs.
- **Test corpus mode:** a setting that also saves the page's captured network metadata (manifest, subtitle responses, player detected, headers *without cookies*) as a fixture bundle in `fixtures/sites/<host>/<date>/`. Adapter tests can replay it offline.
- **Expiry:** captured URLs often expire within minutes. Strategy 2 starts immediately on click; on `403`/`410` it automatically falls back to strategy 3.
- **Implementation pitfalls:** see §A12.3 (FFmpeg segment-extension pickiness, AES keys, untrusted media, codec transcoding) and §A12.2 Y2 (yt-dlp needs Deno + ejs).

### A6.7 Browser choice: Brave
- **Brave is the primary browser.** **Brave Shields** is a built-in ad/tracker blocker (native, uses EasyList/uBlock-style filter lists). Because it's part of the browser, it isn't limited by Chrome's MV3 rules the way uBlock Origin Lite is, and there's nothing extra to install or maintain.
- It's Chromium, so it runs the same MV3 extension. It also ships Widevine (opt-in prompt), so the later DRM phase works in the same browser.
- **Settings:**
  - Shields **Aggressive** for ads/trackers on the separate "unofficial sites" profile; Standard on the main profile.
  - Fingerprinting protection on Standard: Strict can break some embed players.
- **Things to check (spike 0K):**
  - Brave supports the `chrome.sidePanel` extension API.
  - Shields doesn't block the capture hook or the embed players' subtitle/manifest requests on test sites.
  - tabCapture works.
  - If Shields breaks a player, lower Shields for that site only (per-site toggle).
- **Fallbacks:** plain `chromium` + uBlock Origin Lite, or Google Chrome. The extension uses only standard Chromium APIs, so it isn't tied to Brave.

---

## A7. Subtitle pipeline

```
raw (SRT/ASS/VTT/TTML/json3/HLS-VTT/Bilibili JSON/Whisper/OCR)
 → parse → Cue[] → clean (styling, speaker tags, [music], dup lines from roll-up captions)
 → language detect (lingua) → choose target + translation tracks
 → langpack tokens/lemma/reading/inflection → vocab join
 → translation: human track aligned by time overlap  ▸ else NLLB/LLM pre-translation job
 → store (subtitle_line) → push session.tracks → panel
```
- **Sync:** the panel interpolates time from `PlaybackState` (rate-aware) and binary-searches the active cue. Offset ±100 ms per media.
- **Auto-sync:** align a dropped/OCR track to Whisper or speech activity (ffsubsync method).
- **Word highlighting:** used when word timings exist (YouTube auto-captions, Whisper).

---

## A8. Learning engine
- **Vocabulary:** `(lang, lemma_id)`; states unknown/learning/known/ignored.
  - Mining → learning.
  - FSRS stability > 21 days → known.
  - Manual marking; "mark line known".
  - Implicit "probably known" after N unlooked-up sightings.
- **Comprehension score:** known word tokens / all word tokens per episode.
  - ≥ 95% comfortable, 85–95% ideal, < 80% hard.
  - "Learn these first" list = unknown words with the most occurrences.
- **Mining:**

  | Source | Audio | Image |
  |---|---|---|
  | Local/saved | ffmpeg cut | ffmpeg frame |
  | Extension (non-DRM) | tabCapture ring buffer (offscreen document) | `captureVisibleTab` cropped to the video rect |
  | DRM | tabCapture audio | thumbnail fallback |

- **SRS:** FSRS (py-fsrs). Card templates: sentence, listening, word, cloze. "Watch in context" button.
- **Seeding known words:** frequency bands, placement quiz.

---

## A9. UI specification

### A9.1 Side panel (all hosts)
```
┌───────────────────────────────── 380 px ─┐
│ ▣ Ep.3 · 한국어 → English   87% ▓▓▓▓░ ⚙ │
│ [Transcript] [Words 23] [Saved] [Ask]    │
├──────────────────────────────────────────┤
│ 00:41  어제 뭐 했어?                      │  past lines (dimmed, clickable)
│ 00:44  그냥 집에 있었어.                  │
│┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓│
│┃ 00:47  너 진짜 그 사람 만났어?          ┃│  current line, large, words underlined by state
│┃        Did you really meet that person?┃│  translation (blur/hide modes)
│┃  [↻ replay] [★ mine] [? explain]       ┃│
│┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛│
│ 00:51  ░░░░░░░░░░░░░░░░░                 │  upcoming lines (hidden optional)
├──────────────────────────────────────────┤
│ ▼ 만나다 [mannada] verb · #312           │  lookup drawer
│   to meet · past, casual (-았어)        │
│   KRDict · seen 14× · ● learning         │
│   [1 unknown][2 learning][3 known][4 ign]│
├──────────────────────────────────────────┤
│ ◀◀ ▶❚❚ ▶▶  ⏸auto 0.9× ±0ms  src: JW+VTT │  controls + detection source indicator
└──────────────────────────────────────────┘
```
- Unknown-word dots per line; ★ on mined lines; auto-scroll with a "back to now" chip.
- Optional pause while hovering the panel.
- Ruby readings (ja/zh); adjustable font and width.
- **Source picker** (header ⚙): choose target track / translation track among detected ones, "This is the video" picker, start Whisper or OCR, drop a subtitle file.

### A9.2 Hosts
1. Browser side panel (`chrome.sidePanel`; windowed default). If unsupported in Brave (spike 0K): pop-out panel window.
2. **Study layout:** browser-window fullscreen, video/iframe enlarged on the left, shadow-DOM panel (or the side panel) on the right.
3. Desktop player (fully offline).

### A9.3 Desktop app screens
- **Library:** comprehension badges, filters per language, job progress.
- **Player.**
- **Review.**
- **Vocabulary.**
- **Stats.**
- **Settings:** languages, help language and per-target overrides, models (with availability badges/greying per §A4.4), hotkeys, panel, sites, **offline mode** + offline readiness (§A13).
- **Setup wizard:** hardware probe → recommended models → download → dictionaries → pair extension.

### A9.4 Hotkeys
Space play/pause · A/D previous/next line · S replay · W auto-pause · E explain · Q mine · 1–4 word state · T translation · H hide/blur/show · [ ] offset · F study layout.

---

## A10. Data model (SQLite)
```sql
-- app.db
media(id PK, source, site, source_ref, title, episode, lang, duration_ms, sub_offset_ms DEFAULT 0,
      local_path, fingerprint, added_at, last_position_ms)
media_alias(media_id FK, url_pattern, title_norm)               -- mirrors → same media
subtitle_track(id PK, media_id FK, lang, kind, origin, created_at)
subtitle_line(id PK, track_id FK, idx, start_ms, end_ms, text, tokens_json, translation)
lexeme(id PK, lang, lemma, reading, pos, UNIQUE(lang, lemma, reading, pos))
user_word(lexeme_id PK FK, state, seen_count, lookup_count, first_seen_at, updated_at)
token_override(id PK, lang, text, split_json)
card(id PK, lexeme_id FK NULL, template, sentence, translation, notes, audio_path, image_path,
     media_id FK, start_ms, end_ms, created_at)
review_log(id PK, card_id FK, reviewed_at, rating, fsrs_state_json)
job(id PK, kind, media_id, status, progress, payload_json, error, created_at, updated_at)
ai_cache(key PK, value, created_at)
settings(key PK, value_json)                                    -- user prefs (portable)
device_profile(machine_id PK, hardware_json, selected_models_json, updated_at)  -- per device
-- dict.db (read-only): dict_entry, dict_sense (see A5.3)
```

---

## A11. Repository layout
```
LanguageLearningApp/
├─ contracts/schema/            # JSON Schema source of truth → generated TS + Python
├─ apps/
│  ├─ desktop/                  # Electron main + renderer
│  └─ extension/                # MV3 (WXT): background, content, main-world, sidepanel, offscreen
├─ packages/
│  ├─ shared-types/             # generated + hand-written TS types
│  ├─ engine-client/            # typed REST/WS client
│  ├─ side-panel/               # <SidePanel/> + hooks
│  ├─ ui-kit/                   # shared React components, theme
│  └─ adapters/
│     ├─ players/               # html5, jwplayer, videojs, plyr, hlsjs, dashjs, artplayer, dplayer
│     ├─ sites/                 # youtube, bilibili, ardzdf, niconico, rutube, viki, netflix, ...
│     └─ capture/               # main-world fetch/XHR hook, manifest parsers, frame bridge
├─ engine/
│  ├─ app/{api,hub,subtitles,langpacks,dictionary,learning,media,ai,jobs,store,contracts}/
│  └─ tests/
├─ data-pipeline/               # builds dict.db
├─ tools/mock-engine/           # fixture-backed engine for UI/extension work
├─ fixtures/                    # sample episodes, captured network responses, model outputs
└─ docs/
```
**Tooling:**
- pnpm workspaces, TypeScript, Vite, WXT (extension framework), React, Vitest, Playwright.
- uv, FastAPI, pytest, ruff, mypy.
- faster-whisper, CTranslate2, WhisperLiveKit, llama.cpp server, **RapidOCR (ONNX Runtime)**, ffmpeg, yt-dlp (+ Deno), Chromaprint. **No PyTorch** (§A12.4 M9).

**CachyOS setup:**
- **`brave-bin`** (AUR/chaotic-aur) as the main browser, with two profiles: "main" and "unofficial sites". Load the extension unpacked in both. Plain `chromium` is a fallback.
- NVIDIA driver + `nvidia-smi`. CUDA 12/cuDNN 9 as pip wheels in the uv environment.
- `llama.cpp-cuda` (AUR), `ffmpeg`, `chromaprint`, `deno` (for yt-dlp), `jre-openjdk-headless` (VnCoreNLP), `nodejs`, `pnpm`, `uv`. yt-dlp itself lives in the engine's uv environment so it can auto-update.
- If Electron/Brave misbehave on Wayland + NVIDIA: try `--ozone-platform=x11` first (§A12.3 D6).
- Disk: reserve space for the media library + test corpus (an episode is ~0.3–1.5 GB depending on quality cap).

---

## A12. Technical implementation concerns (researched 2026-12-12)

Each concern lists the **evidence** found, the **impact** on this project, the **decision/mitigation**, and the **workstream** that owns it.
Anything marked **VERIFY** is unconfirmed and has a Phase 0 spike.

### A12.1 Browser extension platform (Chromium MV3 / Brave)

| # | Concern | Evidence | Decision / mitigation | Owner |
|---|---|---|---|---|
| E1 | **tabCapture needs the user to invoke the extension on that tab** | Chrome docs: `tabCapture` can only be called after the user invokes the extension (like `activeTab`). The stream ID is single-use and short-lived. | One **"Activate on this tab"** gesture per tab: the toolbar button, or a `commands` keyboard shortcut (default `Alt+L`). That single gesture: get a stream ID in the service worker → pass it to the offscreen document immediately → start the audio ring buffer + open the side panel. The panel shows an "Activate" button while not activated. | 5E |
| E2 | **Capturing a tab mutes its audio for the user** | Chrome docs: once a tab's MediaStream is obtained, that tab's audio stops playing to the user; the fix is routing it through an `AudioContext` to the output. | The offscreen document pipes the captured stream → `AudioContext.destination` (playback) **and** → AudioWorklet (ring buffer / PCM for Whisper). Volume is still controlled by the page's player. Test that A/V sync is unaffected. | 5E |
| E3 | **Only one offscreen document per extension**, and offscreen documents can only use the `runtime` API | Chrome offscreen docs. `AUDIO_PLAYBACK` reason auto-closes after 30 s without audio; `USER_MEDIA` has no lifetime limit. | **One multiplexed offscreen document** (reasons `USER_MEDIA` + `AUDIO_PLAYBACK`) hosts all of these: audio ring buffers for every captured tab, PCM streaming, OCR frame sampling and mining clip encoding. It talks only through `chrome.runtime` messaging with the service worker. | 5E, 6F, 6G |
| E4 | **MV3 service worker gets terminated** | Chrome docs: since Chrome 116, sending WebSocket messages within the 30 s window keeps the worker alive. Messages from offscreen documents also reset the timer. | Minimum Chrome 116. Service worker sends a 20 s keepalive ping. **No state lives only in the service worker**: sessions live in the engine, buffers in the offscreen document. On restart the service worker rebuilds its state from the engine + `chrome.storage.session`. | 2H, 5B |
| E5 | **Chrome Local Network Access (LNA)** permission prompts for loopback, launched in Chrome 142 | Chrome blog/docs. A Chrome team member said extensions with the right host permissions are not affected (forum, not official docs). Newer docs say WebSockets to loopback are gated too. Docs conflict. | Engine traffic **only from extension contexts** (service worker, offscreen doc, side panel page), **never from content scripts** (those run with the page's origin and would trigger LNA/CORS). Add host permission `http://127.0.0.1/*`. **VERIFY** in spike 0M. Fallback: use **native messaging** for all engine traffic (E6). | 0M, 5B |
| E6 | **How does the extension find and authenticate the engine?** | — | Use **native messaging** (`chrome.runtime.connectNative`): the desktop app registers a native host manifest (Brave: `~/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts/`; Chromium: `~/.config/chromium/NativeMessagingHosts/`). The host tells the extension the engine port + token, so pairing needs no manual code. Data then flows over WebSocket. Native messaging is a full fallback channel if LNA blocks WebSocket (watch the **1 MB per message limit from host → extension**: chunk big payloads). | 2A, 2H |
| E7 | **MAIN-world scripts have no extension APIs, and pages can fake their messages** | Chrome content-script docs: `world: "MAIN"` (MV3 only), `all_frames`, `match_origin_as_fallback` (MV3) for `about:`/`blob:`/`data:` frames. | Declare the hook statically in the manifest: `world: MAIN`, `run_at: document_start`, `all_frames: true`, `match_origin_as_fallback: true`. MAIN → isolated via `window.postMessage` with a structured envelope. **Everything from MAIN is treated as untrusted** (a page can send the same messages): schema-validated, size-limited, never executed or rendered as HTML. | 5A |
| E8 | **MV3 webRequest can't read response bodies; blocking webRequest is gone** | Chrome webRequest docs | Bodies come from the MAIN-world fetch/XHR wrapper (`response.clone()`). webRequest is used **read-only** for headers (E9) and for detecting media/manifest URLs. `chrome.debugger` is only a dev tool (it shows a banner). | 5A |
| E9 | **Reading Referer/Cookie for downloads** | Chrome docs: `onSendHeaders` gives `Referer`/`Cookie` only with `extraHeaders` + host permissions; `extraHeaders` has a performance cost. | Register the `extraHeaders` listener **only while a download dialog is open or test corpus mode is on**, filtered to media/xhr request types. Cookies are held in memory per job, **never written to fixtures or logs**. | 6J |
| E10 | **`captureVisibleTab` is rate-limited to 2 calls/s** | Chromium `MAX_CAPTURE_VISIBLE_TAB_CALLS_PER_SECOND = 2` | Use `captureVisibleTab` only for mining screenshots (one per mine). **OCR frames come from the tabCapture video track** in the offscreen document (`ImageCapture`/canvas at 1–2 fps, cropped), not from `captureVisibleTab`. | 5E, 6G |
| E11 | **Fullscreen needs a user gesture in the requesting frame; gestures don't pass through `postMessage`** | MDN/W3C. Iframes need `allowfullscreen`/`allow="fullscreen"`. | The study layout uses **`chrome.windows.update({state: "fullscreen"})`** (browser-window fullscreen, no page gesture needed) + top-frame CSS that makes the video/iframe fill the left area + the side panel or injected panel on the right. Page-level `requestFullscreen` is used only from a click on our own button in the top frame. **VERIFY**: whether Chrome/Brave keep the side panel visible in window fullscreen (spike 0C). | 6H |
| E12 | **Brave sidePanel support unconfirmed** | No Brave docs found; a Brave community report (Brave 1.65 / Chromium 124) says opening an extension in the sidebar failed while it worked in Edge. | **VERIFY** in spike 0K. Fallbacks, in order: injected shadow-DOM panel (the same component used by the study layout), or a **pop-out panel window** (`chrome.windows.create({type: "popup"})`) snapped next to the browser. The panel component doesn't care which host it runs in. | 0K, 5D |
| E13 | **Anti-tamper scripts on unofficial sites** detect wrapped `fetch` (via `Function.prototype.toString`), use `debugger` traps, or re-grab native functions from fresh iframes | Common practice on those sites | Wrappers keep native `toString` output, are installed at `document_start` in **every** frame including new `about:blank` iframes (via `match_origin_as_fallback`). If a site still evades the hook, Tiers 3/4 (tab audio) don't depend on the page. | 5A, 6C |

### A12.2 YouTube

| # | Concern | Evidence | Decision / mitigation | Owner |
|---|---|---|---|---|
| Y1 | **Caption (`timedtext`) requests need a Proof-of-Origin token (`pot`)**. Requests built by hand return an empty HTTP 200. | youtube-transcript-api issue, DEV article, OpenCLI PR (reads the player's own timedtext URL from resource timing) | **Never build caption URLs.** Capture the player's own timedtext response via the fetch/XHR hook. To make the player fetch a track, the adapter switches captions on through the player API (`setOption('captions','track', …)`) and hides YouTube's own caption display with CSS. Also capture the translated-track variant (`&tlang=en`) when the help-language track is missing. | 5C |
| Y2 | **yt-dlp needs an external JavaScript runtime for YouTube** (since 2025.11.12; Deno is the default) plus the `yt-dlp-ejs` component; YouTube without a runtime is deprecated. PO token providers are separate plugins. | yt-dlp issues, OSnews, Gigazine | Install `deno` (CachyOS repo). Use the pip `yt-dlp[default]` package (includes ejs) inside the engine's uv environment, **auto-updated weekly** (a job) because YouTube changes often. Optional PO-token provider plugin (e.g. bgutil) when formats/subtitles go missing. Health check: a test download of a short known video. | 5F |
| Y3 | YouTube is a single-page app; video changes without page loads | — | Listen to `yt-navigate-finish`, and watch the URL + `<video>` `src`/`loadedmetadata`; close/open engine sessions accordingly. | 5C |

### A12.3 Downloading and media processing

| # | Concern | Evidence | Decision / mitigation | Owner |
|---|---|---|---|---|
| D1 | **FFmpeg's HLS demuxer is "picky" about segment extensions** since 2025 (`extension_picky` default on; `allowed_segment_extensions` split off). Disguised segments (`.png`, `.jpg`, no extension) are rejected. | FFmpeg-devel patches + trac #11435 | **Strategy 3 never hands ffmpeg a remote m3u8.** It fetches segments itself, strips prefixes, writes clean local `.ts`/`.m4s` files and a local playlist/concat list, then ffmpeg only remuxes. For strategy 2 with a disguised-segment host, pass `-extension_picky 0` (or `-allowed_segment_extensions ALL`) **only for that job**. | 6J |
| D2 | **Untrusted media files parsed by ffmpeg** (malicious files are possible on unofficial sites) | General | ffmpeg runs as a subprocess with a timeout, CPU/memory limits (`prlimit`) and no network (`-protocol_whitelist file,crypto` for local inputs). Keep ffmpeg updated (rolling CachyOS package). | 3D, 6J |
| D3 | **HLS AES-128 keys** also need the right headers/cookies, and keys can rotate per segment range | HLS spec | Strategy 3 fetches keys in-frame too; the decryption is done in the engine (`cryptography` AES-CBC, IV from the playlist or segment sequence). | 6J |
| D4 | **Captured URLs expire / are tied to IP or session** | — | Start immediately; fall back to strategy 3 on 403/410/expired; resumable segment-level jobs; re-capture the manifest by asking the panel to reload the player if a job stalls. | 6J |
| D5 | **Electron `<video>` codec support:** H.264/AAC/VP9/AV1/Opus are fine. **HEVC needs platform hardware decoding** (Chromium lists it as hardware-only). **NVIDIA has no VA-API on Linux**, so HEVC won't play. AC3/E-AC3/DTS audio is unsupported. | Chromium audio/video docs, NVIDIA forum, Opera report | The media import job checks codecs with ffprobe: **remux** (MKV → MP4/fMP4) if all codecs are supported; **transcode audio only** (AC3/DTS → AAC/Opus, cheap) when needed; **transcode HEVC → H.264 with NVENC** (`h264_nvenc`, fast on GPU) into a cache when needed. AV1 software decode (dav1d) is fine on CPU for 1080p. | 3A, 3G |
| D6 | **Electron on Wayland + NVIDIA:** GPU process crashes, flicker (explicit sync), fullscreen freezes on KDE | Arch forums, NVIDIA forums, KDE bug 499426. Electron 38.2+ runs on Wayland by default. | Settings → **"Compatibility mode"**: `--ozone-platform=x11` (XWayland) and/or `--disable-gpu-compositing`; auto-suggested after a GPU-process crash. Video decode is software anyway on NVIDIA/Linux (fine for 1080p H.264). | 2G |

### A12.4 Local AI

| # | Concern | Evidence | Decision / mitigation | Owner |
|---|---|---|---|---|
| M1 | **faster-whisper/CTranslate2 needs CUDA 12 + cuDNN 9** (latest ctranslate2) | faster-whisper README | Use pip wheels `nvidia-cublas-cu12` + `nvidia-cudnn-cu12` in the uv environment; set `LD_LIBRARY_PATH` at engine start from the wheel paths; pin ctranslate2 + faster-whisper versions together. | 2E, 4A |
| M2 | **`large-v3-turbo` int8 uses ~1.1–1.8 GB VRAM** (measured), much less than often-quoted figures | RunPod benchmark; faster-whisper issue #1030 (~1.5 GB int8 vs ~2.5 GB fp16) | Registry values for the Low profile: turbo int8 ≈ 1.6 GB. NLLB-600M int8 (~1 GB) fits alongside it in the same process on 4 GB. | 2E |
| M3 | **Whisper hallucinates on silence/music/noise** (repeated lines, "Thanks for watching") | Well-known Whisper behavior | `vad_filter=True` (Silero VAD), `condition_on_previous_text=False`, `no_speech_threshold`, `compression_ratio_threshold`, **force the language** per media (no auto-detect per chunk), drop cues that repeat > 2× or whose average log-probability is very low. Mark Whisper tracks "machine" in the UI. | 4A, 6F |
| M4 | **Live transcription latency:** Whisper-Streaming (LocalAgreement-2) ≈ **3.3 s** on long-form speech; SimulStreaming/AlignAtt (WhisperLiveKit) is newer and likely lower | arXiv 2307.14743; WhisperLiveKit docs | Use **WhisperLiveKit** (SimulStreaming backend, LocalAgreement as fallback) as the live engine. Target "≤ 3–4 s" (not "< 3 s"). The side panel tolerates delay better than an overlay. Offer **"pre-scan"**: if the stream can be downloaded, batch-transcribe it first for exact timing. | 6F |
| M5 | **Each CUDA process costs VRAM for its context** (~300–500 MB), which matters on 4 GB | General CUDA behavior | **At most two CUDA processes:** (1) the engine's AI worker process (Whisper + NLLB + OCR share one CUDA context), (2) `llama-server`. VRAM accounting uses **NVML measured usage**, not estimates. To free VRAM, **stop the llama-server process** (unloading inside it is not enough). | 2E |
| M6 | **NLLB-200 is CC-BY-NC** (fine for personal use) and translates **single sentences without context**. Subtitle cues are often half-sentences. | Hugging Face model cards | Before MT, **merge cues into sentences** (punctuation + pause gaps), translate, then **split the translation back** over the original cues by length ratio/alignment. Pass glossary terms (names) through untranslated. NLLB codes: `jpn_Jpan, kor_Hang, zho_Hans/zho_Hant, vie_Latn, deu_Latn, rus_Cyrl, eng_Latn`. | 4B |
| M7 | **Small LLMs are weaker** (below 4B performs noticeably worse in MT studies) | arXiv/ACL 2026 papers | 4B is the floor for the Low profile. Spike 0E candidates: **Qwen3-4B-Instruct-2507**, **Gemma 3 4B**, **YanoljaNEXT-Rosetta-4B** (translation-tuned Gemma 3, covers ja/ko/vi, GGUF available), **Tiny Aya**. Pick per task: translation-tuned model for MT on Mid+, general instruct model for Explain/Ask. | 0E, 4C |
| M8 | **PaddleOCR GPU is fragile** (reports of ~0% GPU use; paddlepaddle-gpu pins its own CUDA, which can conflict with ctranslate2's CUDA 12/cuDNN 9) | VideOCR issues/user reports | Use **RapidOCR (ONNX Runtime)** with PP-OCRv5 models, **CPU by default**: the subtitle area is cropped and sampled at 1–2 fps, so CPU is enough. ONNX Runtime CUDA execution provider is optional on Mid+. No paddle dependency. | 6G |
| M9 | **Python packaging size:** torch + CUDA makes PyInstaller bundles ~3 GB; CUDA libs must be collected explicitly | PyTorch forums, pyinstaller-hooks-contrib | **No torch in the engine.** Stack = ctranslate2 (~40 MB wheel) + onnxruntime + llama.cpp (separate binary) + spaCy (CPU) + tokenizers. For personal use, run from the uv environment; package later only if needed. | 1A |

### A12.5 Language data and tools

| # | Concern | Evidence | Decision / mitigation | Owner |
|---|---|---|---|---|
| L1 | **KRDict:** the official Open API needs a free key and allows **50,000 requests/day**. Bulk download of the multilingual data and its reuse license are **unclear**. | krdict.korean.go.kr Open API page | Spike: check for a bulk download first. Else a **one-time rate-limited crawl** (< 50k/day, cached into `dict.db`, resumable) for headwords up to frequency rank ~30k, for your help languages. Supplement with **우리말샘 (opendict)** download (monolingual Korean) + Wiktionary ko/en. Personal use only; don't redistribute the built DB. | 2B |
| L2 | **kaikki.org non-English editions exist** (de, fr, es, ru, zh since 2024; later lists include ja, ko, ~21 editions) but **some have gaps** (German entries without senses, Chinese entries without part of speech) | wiktextract issue tracker, wty docs | Merge several editions per lemma; drop entries with no senses; rank sources per (target, help language) pair; the dictionary build reports coverage per pair. | 2B |
| L3 | **Vietnamese segmentation quality varies:** informal benchmark puts underthesea at ~80% and pyvi at ~58% segmentation accuracy; VnCoreNLP reports 97.9% F1 and 62k words/s but needs Java | huybik benchmark, VnCoreNLP paper | Default **VnCoreNLP RDRSegmenter** via `py_vncorenlp` (JRE in the environment), underthesea as a pure-Python fallback. Segmentation runs once per track in batch, so speed is not critical. Gold set decides. | 2C-vi |
| L4 | **SudachiDict format change:** after v20260723 the dictionaries use a new binary format that needs **SudachiPy ≥ 0.7** | SudachiDict PyPI | Pin `sudachipy>=0.7` + matching `sudachidict-core` (~70 MB); use `full` only if proper nouns matter. Mode C for lookups, A for splitting. | 2C-ja |
| L5 | **Kiwi** claims better ambiguity resolution and speed than other open-source Korean analyzers (author's claims) | Kiwi paper | Use kiwipiepy as planned; the gold set verifies it on subtitle language (casual speech, contractions). | 2C-ko |
| L6 | Subtitle text is **casual and fragmentary** (slang, contractions, interjections, mixed scripts, speaker dashes, ASS styling) | — | Normalization pass per language before tokenizing; interjection and name lists → `ignored`; gold sets come from real subtitles, not news text. | 2C-*, 2D |

### A12.6 Engine, data and concurrency

| # | Concern | Decision / mitigation | Owner |
|---|---|---|---|
| C1 | SQLite written by the API + job workers | WAL mode, `busy_timeout`, **one writer**: workers send results to the main engine process, which writes them. | 2A |
| C2 | Time sync across processes (page → service worker → side panel) adds latency | Send `PlaybackState` on play/pause/seek/ratechange events + 4 Hz heartbeat with a `performance.now()` timestamp; the panel interpolates. Measured drift target < 100 ms. | 5B |
| C3 | Port conflicts / engine discovery | The engine binds an ephemeral port and writes it to `$XDG_RUNTIME_DIR/<app>/engine.json`; native messaging host (E6) and Electron read it from there. | 2A |
| C4 | Media identity fingerprints | Feed PCM from the offscreen ring buffer → WAV chunk → `fpcalc -raw`; compare with a sliding offset (the same episode on mirrors may have different intros/ads). | 6D |
| C5 | Hostile page data reaching the UI | All page-derived strings are rendered as text nodes; subtitle size limits (e.g. 5 MB/track, 20k cues); HTML/ASS tags stripped in the engine. | 2D, 2F |

---

## A13. Offline capability matrix

**Goal:** after first-time setup, everything except *watching online streams themselves* works with no internet.

### A13.1 Feature by feature

| Feature | Offline? | How it works offline | Needs internet for |
|---|---|---|---|
| Desktop player: local files (MKV/MP4/…, embedded or external subtitles) | ✅ Full | ffmpeg remux/transcode locally (§A12.3 D5) | — |
| Downloaded episodes (YouTube via yt-dlp, unofficial sites via stream downloader) | ✅ Full | Played from the local library; tracks/cards linked by media identity | The download itself |
| Side panel: transcript, current line, listening modes, hotkeys | ✅ Full | Bundled UI; no remote assets/fonts (CJK fonts shipped locally) | — |
| Tokenization, readings, inflection notes (6 languages) | ✅ Full | Language packs + their local models/dictionaries | — |
| Dictionary lookups (chain steps 1–2) | ✅ Full | `dict.db` | Building `dict.db` (once) |
| Contextual definitions (chain steps 3–4), Explain line, Ask | ✅ Full | Local LLM via llama.cpp | — |
| Subtitle translation (dual subtitles) | ✅ Full | Human tracks aligned locally; NLLB/LLM pre-translation on device | — |
| Whisper subtitles (batch) | ✅ Full | faster-whisper on GPU/CPU | — |
| Live Whisper on tab audio | ✅ for the processing | Local WhisperLiveKit | The stream being watched |
| OCR of burned-in subtitles | ✅ for the processing | RapidOCR local models | The stream being watched |
| Bring-your-own subtitle files + auto-sync | ✅ Full | Local files; local alignment | — |
| Mining (cards with audio + image) | ✅ Full (desktop) / ✅ processing (browser) | ffmpeg / offscreen document | — |
| SRS review, vocabulary, comprehension scores, stats | ✅ Full | SQLite | — |
| Hardware detection, model switching, greyed-out options | ✅ Full | NVML/psutil; registry knows which assets are installed | Downloading a model not yet installed |
| Media identity (mirrors) | ✅ for matching | Title parsing + Chromaprint locally | — |
| Watching YouTube / free sites / unofficial sites in the browser | ❌ by nature | — | The video stream |
| yt-dlp self-update, model/dictionary downloads | ❌ by nature | Queued until online; never required to keep studying | Yes |

### A13.2 Rules that keep it offline
1. **No feature calls a cloud API.** The only network users are listed in A13.1 (streams, downloads, setup/updates). They all go through one `engine/app/net.py` gateway, which refuses everything while **Offline mode** is on.
2. **All runtime assets are in the model/asset registry** (§A4.3 `kind: asset`): Whisper/NLLB/LLM/OCR models, spaCy `de/ru` models, SudachiDict, Kiwi model, VnCoreNLP jar + models, jieba/pypinyin/OpenCC data, lingua models, `dict.db` sources, CJK fonts. **Settings → "Download everything for offline"** installs all of them; `/offline/status` reports gaps per feature.
3. **No library is allowed to download at runtime.** The engine sets `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, points every library at local asset paths (RapidOCR, py_vncorenlp, underthesea, WhisperLiveKit model dirs), and pre-fetches anything a library would lazily download during setup.
4. **Extension and desktop UI bundle all code and assets** (MV3 forbids remote code anyway); no web fonts or CDNs.
5. **Jobs that need the network** (downloads, yt-dlp update) wait in the queue with status "waiting for network" instead of failing.

### A13.3 How offline is verified
- **Engine CI test** runs the whole engine test suite inside a network namespace with no network (`unshare -rn`), except the explicitly marked download tests.
- **Desktop end-to-end test** (Phase 3 and Phase 7 exits): disconnect, then watch → lookup → explain → mine → review on a local file and on a downloaded episode.
- Each workstream card states its offline requirement. The phase exit checks include the offline test.

---

# PART B — EXECUTION PLAN

## Dependency overview

```
Phase 0  Spikes ───────────────► (findings feed contracts and model choices)
Phase 1  Contracts + skeleton ─► unlocks everything; mostly one person
Phase 2  Foundations           2A engine core │ 2B dict.db │ 2C×6 langpacks │ 2D subtitles │ 2E hardware+models │ 2F side panel UI │ 2G desktop shell │ 2H extension shell
Phase 3  Local-file slice      3A player host │ 3B lookup │ 3C vocab │ 3D mining │ 3E review │ 3F vocab screen │ 3G import+jobs │ 3H settings + offline mode
Phase 4  AI layer              4A ASR │ 4B MT + pre-translation │ 4C LLM + explain/ask │ 4D definitions 3–4 │ 4E settings/model UI
Phase 5  Extension + YouTube   5A capture hook │ 5B frame bridge + session │ 5C YouTube │ 5D browser panel host │ 5E tab A/V capture + PCM + mining │ 5F save offline
Phase 6  Any site + unofficial 6A player adapters │ 6B HLS/DASH subs │ 6C main-video + ads │ 6D media identity │ 6E BYO subs + autosync │ 6F live Whisper │ 6G OCR + blur │ 6H study layout │ 6I free official sites │ 6J stream downloader
Phase 7  Learning intelligence 7A comprehension + Words tab │ 7B seeding │ 7C listening modes │ 7D stats ──► 7E hardening (after 7A–7D)
Phase 8  Scale + extras        8A DRM sites │ 8B LAN compute node │ 8C Windows │ 8D more backends │ 8E Anki │ 8F pitch accent etc.
```

Phases are sequential. **Inside a phase, every workstream can run in parallel** unless a card says otherwise.

| Phase | Parallel lanes | Same-phase dependencies (handled via stubs/mocks, rule 7) | Must be sequential |
|---|---|---|---|
| 0 | 15 spikes | none | — |
| 1 | 2 (1A, 1B) | 1B needs 1A's schemas started | — |
| 2 | 13 (2A, 2B, 2C×6, 2D, 2E, 2F, 2G, 2H) | 2G/2H/2F use the mock engine; 2D uses langpack stubs | — |
| 3 | 8 | 3G pipeline calls 3C's `annotate` stage via stub; 3A uses 3D's `/cards` via mock | — |
| 4 | 5 | 4B's LLM translation and 4D use 4C's `ModelBackend` via stub | — |
| 5 | 6 | 5C/5D use 5B's bridge via stub; 5F independent | — |
| 6 | 10 | 6J needs 6B's manifest parser (start 6J with strategy-2 work first); 6D/6E/6F all consume 5E's `audio.pcm` (already merged) | — |
| 7 | 4 + 1 | — | 7E runs after 7A–7D merge |
| 8 | 7 (pick as needed) | — | — |

---

## Phase 0 — Spikes (all parallel, throwaway code in `spikes/`)

**Goal:** remove technical unknowns before contracts are frozen. Each spike writes `spikes/<id>/FINDINGS.md`.

| ID | Spike | Read | Done when |
|---|---|---|---|
| 0A | MAIN-world fetch/XHR hook on YouTube, Bilibili, ARD Mediathek **and 2–3 unofficial K-drama/anime sites with iframe embeds** | A6 | Subtitle responses captured from inside cross-origin iframes; list of players seen (JW/Video.js/…) |
| 0B | tabCapture audio ring buffer in an offscreen document (user-gesture activation, AudioContext playback so the tab isn't muted); cut a clip on demand | A8, A12.1 E1–E3 | 5 s clip saved; tab audio still audible; works when the video is in an iframe |
| 0C | Study layout prototype: `chrome.windows.update` fullscreen + CSS enlarging the iframe left + panel right; also test side panel visibility in window fullscreen vs. DOM fullscreen | A9.2, A12.1 E11 | Works on YouTube + 1 unofficial site; side panel fullscreen behavior documented |
| 0D | faster-whisper on 4 GB GPU: turbo int8, large-v3 int8, medium, small; batch with VAD/hallucination filters; live latency with WhisperLiveKit (SimulStreaming vs LocalAgreement) | A4, A12.4 M1–M4 | Table of real-time factor, VRAM (NVML measured), hallucination rate, live latency for 6 languages |
| 0E | MT/LLM bench: NLLB-600M/1.3B (with cue→sentence merging), Qwen3-4B-Instruct-2507, Gemma 3 4B, YanoljaNEXT-Rosetta-4B, Tiny Aya (full GPU); 7–9B and 14B offload | A4, A5.3, A12.4 M5–M7 | 20 lines/language scored; tokens/s and VRAM/RAM recorded → fills `registry.yaml` quality/speed |
| 0F | Tokenizers for 6 languages on real subtitle lines (incl. VnCoreNLP vs underthesea; SudachiPy ≥ 0.7) + KRDict bulk-download check | A5, A12.5 | 50 lines/language tokenized; problems listed; KRDict data route decided |
| 0G | yt-dlp import (YouTube with Deno runtime + generic) + Electron `<video>` playback of results | A6.5, A12.2 Y2 | Video + subs play in Electron |
| 0H | Hardware probe prototype (NVML, psutil, CUDA check, benchmark) | A4.1 | JSON profile printed on this machine |
| 0I | Burned-in subtitle OCR: tabCapture video frame (offscreen) → crop → RapidOCR CPU | A6.3, A12.4 M8 | English hardsub line read with < 1 s latency at 1 fps sampling |
| 0J | Audio fingerprint: fpcalc on 2 min of tab audio from two mirrors of the same episode | A6.3 | Same episode matched across mirrors |
| 0K | **Brave compatibility:** sidePanel API, tabCapture, offscreen documents, capture hook with Shields Standard/Aggressive on YouTube + 3 unofficial sites | A6.7 | Works, or the per-site Shields workarounds are listed; decision Brave vs. Chromium + uBO Lite confirmed |
| 0L | **Stream download** on 3 unofficial sites: strategy 2 (captured URL + headers → yt-dlp/ffmpeg) and strategy 3 (in-frame segment fetch → ffmpeg) | A6.5 | One full episode per site downloaded and playable in Electron; cases where URLs expire, referer checks or disguised segments are documented |
| 0M | **Engine connectivity:** WebSocket from service worker/offscreen/side panel to `127.0.0.1` in current Brave + Chromium (Local Network Access prompts?), native messaging host round-trip, 1 MB chunking | A12.1 E5–E6 | Channel decision recorded: WebSocket + native messaging discovery, or native messaging only |
| 0N | **Electron media on CachyOS/NVIDIA/Wayland:** H.264/AAC/VP9/AV1/Opus playback, HEVC/AC3 failure confirmed, NVENC transcode speed, Wayland vs `--ozone-platform=x11` stability | A12.3 D5–D6 | Codec matrix + default launch flags recorded |
| 0O | **YouTube caption capture with `pot`:** toggling captions through the player API makes the player fetch json3; hook captures it; `tlang` variant | A12.2 Y1 | Tracks captured on 10 videos without building URLs |

**Phase 0 exit:** all FINDINGS.md written; contracts/models updated with what was learned. Every spike also notes **what it needs at runtime offline** (assets, models) so the asset registry (§A13.2) is complete.

---

## Phase 1 — Contracts and skeleton (sequential, 1 owner; 1B can run alongside 1A)

### 1A — Monorepo and contracts
- **Depends on:** Phase 0 · **Owns:** root, `contracts/`, `packages/shared-types`, `engine/app/contracts`, `tools/mock-engine`, `fixtures/`
- **Read:** A2, A3, A10, A11
- **Build:**
  - pnpm + uv workspaces.
  - JSON Schemas for every type in A3 with code generation to TS and Python.
  - REST/WS spec (OpenAPI generated from FastAPI stubs).
  - DB migrations (A10).
  - Mock engine with fixtures (one episode per language).
  - Auto-discovery scaffolding for routes, job kinds, pipeline stages, desktop screens, panel tabs/modes, offscreen modules (rule 6).
  - CI: lint, typecheck, test, codegen check, **offline engine test harness** (`unshare -rn`, §A13.3).
- **Done when:** `pnpm build` + `uv run pytest` pass. The mock engine serves all endpoints and WS events in A3.2 (including `audio.pcm`, `ocr.frame`, `ingest.segment`). Generated types are committed. `CONTRACT_VERSION=1`.

### 1B — Interface stubs
- **Depends on:** 1A schemas started · **Owns:** stub files only
- **Read:** A4.3, A5.1, A6.4, A3.3
- **Build:** empty `LanguagePack`, `ModelBackend`, `PipelineStage`, `PlayerAdapter`, `SiteAdapter`, `PlayerControls`, `OffscreenModule` interfaces + base classes + one "echo" implementation of each, for tests.
- **Done when:** each interface has a passing test using its echo implementation.

**Phase 1 exit:** every later workstream can start using only the contracts + mock engine.

---

## Phase 2 — Foundations (all parallel)

### 2A — Engine core
- **Owns:** `engine/app/api/app.py` + `api/routes/{pair,health,sessions,settings,jobs}.py`, `engine/app/{hub,store,jobs/core,net.py}`, native messaging host · **Read:** A2, A3.2, A10, A12.1 E5–E6, A12.6
- **Build:**
  - FastAPI app, WebSocket hub, pairing + token auth (extension origin + desktop only), SQLite store with migrations.
  - Persistent job queue with progress events.
  - Settings service (user prefs vs. device profile).
  - Network gateway `engine/app/net.py` with Offline mode switch (§A13.2 rule 1).
  - Native messaging host + `install-native-host` command (Brave + Chromium manifest paths), engine discovery file (§A12.6 C3).
- **Offline:** everything here works with no network.
- **Done when:** the contract test suite passes against the real engine for `/pair`, `/health`, `/sessions`, `/settings`, `/jobs`, and the WS echo/playback flow.

### 2B — Dictionary pipeline
- **Owns:** `data-pipeline/`, `engine/app/dictionary/` · **Read:** A5.3, A10, A12.5 L1–L2
- **Build:**
  - Downloaders + parsers for JMdict, KANJIDIC2, CC-CEDICT, HanDeDict, KRDict, kaikki Wiktionary (ja, ko, zh, vi, de, ru, en editions where they exist) and frequency lists → `dict.db` with full-text search.
  - Lookup steps 1–2 of the chain.
  - Debug CLI `engine lookup <lang> "<sentence>"` (tokenize via langpacks → dictionary), used for the Phase 2 integration check.
- **Offline:** building needs internet once; lookups are fully offline. Source downloads are registered as assets.
- **Done when:** `dict.db` builds reproducibly. A lookup of 20 sample lemmas per language returns glosses in at least 3 help languages, in < 20 ms.

### 2C — Language packs (6 parallel sub-streams: 2C-ja, 2C-ko, 2C-zh, 2C-vi, 2C-de, 2C-ru)
- **Owns:** `engine/app/langpacks/<code>/` · **Read:** A5.1, A5.2, A12.5, Spike 0F findings
- **Build:** tokenize, lemma, reading, inflection_note, normalize, group; `gold.jsonl` with 50+ lines. Register every model/data file the pack needs as an asset (§A13.2).
- **Offline:** tests run inside the no-network harness; no lazy downloads.
- **Done when:** ≥ 95% token/lemma agreement with the gold set; 1,000 lines tokenized in < 2 s on CPU.

### 2D — Subtitle service
- **Owns:** `engine/app/subtitles/` · **Read:** A7, A3.1
- **Build:**
  - Parsers (SRT, ASS, VTT, TTML/DFXP, YouTube json3, Bilibili JSON). HLS-segmented VTT stitching is 6B.
  - Cleaning, roll-up deduplication, language detection, dual-track alignment, offset.
  - Auto-sync (speech-activity based; Whisper alignment hook for later).
  - Pipeline runner with stages from rule 6 (parse/clean/detect/tokenize implemented here; `annotate` and `translate` stages are stubs filled by 3C/4B).
- **Done when:** all fixtures in `fixtures/subtitles/` parse; alignment tests pass.

### 2E — Hardware probe, model registry, downloader, GPUScheduler
- **Owns:** `engine/app/ai/{hardware,registry,downloader,scheduler,worker}`, `engine/app/api/routes/{hardware,models,offline}.py` · **Read:** A4 (all), A12.4 M1/M2/M5, Spikes 0D/0E/0H
- **Build:**
  - Probe (A4.1), profile classification (A4.2), `registry.yaml` with all model tiers, availability rules (A4.4).
  - Resumable downloader with sha256 check, for models **and all other assets** (`kind: asset`); `/offline/status`, `/assets/download-all`.
  - GPUScheduler with NVML-measured VRAM accounting and LRU eviction.
  - **AI worker process** (one CUDA context hosting Whisper/NLLB/OCR backends, §A12.4 M5) with a backend plug-in interface.
  - Offline env setup (`HF_HUB_OFFLINE=1`, local asset paths).
  - `/hardware`, `/models`, `/offline/status`, `/assets/download-all` in `engine/app/api/routes/{hardware,models,offline}.py` (owned by 2E).
- **Done when:**
  - On this machine: profile = Low, defaults chosen, 27–32B greyed out with a reason, 7–14B "runs, slower".
  - Simulated profiles (CPU-only / High / Ultra via env override) give the correct availability in unit tests.

### 2F — `<SidePanel/>` UI (against the mock engine)
- **Owns:** `packages/side-panel` (core, `src/tabs/transcript`), `packages/ui-kit` · **Read:** A9.1, A3.1, A3.3, A13
- **Build:**
  - Transcript view, current line, word underlines, lookup drawer, controls, tabs (Words/Saved/Ask shells), source picker, listening modes (hide/blur).
  - Hotkeys; virtualized list (10k cues smooth). Bundled CJK fonts (no web fonts).
  - Empty tab/mode slots (`tabs/words`, `tabs/saved`, `tabs/ask`, `modes/*`) for later workstreams.
- **Done when:** Storybook (or a demo page) shows all states with mock data for all 6 languages including ruby text; 60 fps scrolling with 10k cues.

### 2G — Desktop app shell
- **Owns:** `apps/desktop` · **Read:** A2, A9.3, A12.3 D6
- **Build:**
  - Electron main (starts/monitors/restarts the engine, tray, single instance), file-based routing (`src/screens/<screen>/`), screen shells.
  - Setup wizard UI and Settings → Models screen with availability badges/greying (data from the mock).
  - Compatibility-mode launch flags (Wayland/X11, §A12.3 D6).
- **Done when:** the app launches the mock or real engine. The wizard flow works end-to-end against the mock. Unavailable models are greyed out with tooltips.

### 2H — Extension shell
- **Owns:** `apps/extension` · **Read:** A2, A3.2, A12.1 E4–E6
- **Build:**
  - WXT project with the **complete** MV3 manifest so nobody edits it later (rule 6): host permissions `<all_urls>` + `http://127.0.0.1/*`; permissions `sidePanel`, `tabCapture`, `offscreen`, `scripting`, `storage`, `webRequest`, `cookies`, `nativeMessaging`, `webNavigation`, `unlimitedStorage`; `commands` (activate `Alt+L`, study layout `F`); MAIN-world content script declaration (§A12.1 E7); `minimum_chrome_version: 116`.
  - Background worker with the engine WebSocket + 20 s keepalive + reconnect; native-messaging discovery/pairing; side panel page that loads `<SidePanel/>` with mock data.
  - Offscreen document host that loads `OffscreenModule`s (rule 6).
- **Done when:** the extension pairs with the mock engine via native messaging and shows the panel with fixture data in Brave and Chromium.

**Phase 2 exit (integration):** the real engine + desktop shell + extension shell all connect. the debug CLI `engine lookup` returns tokens + glosses with real `dict.db` + langpacks for all 6 languages. The engine test suite passes in the no-network harness.

---

## Phase 3 — Vertical slice: studying local files offline (all parallel)

### 3A — Desktop player host
- **Owns:** `apps/desktop/src/screens/player`, `engine/app/media/transcode.py` · **Read:** A9.2, A3.3, A7, A12.3 D5 · **Depends on:** 3D's `/cards` via mock (rule 7)
- **Build:**
  - `<video>` + `<SidePanel/>` host, `PlayerControls`, PlaybackState to the engine, offset hotkeys.
  - ffprobe codec check → remux / audio transcode / NVENC HEVC→H.264 cache (§A12.3 D5); embedded subtitle track selection.
  - Native fullscreen with the panel.
- **Done when:** an MKV with embedded ASS subtitles plays with a synced panel.

### 3B — Lookup integration
- **Owns:** `engine/app/api/routes/lookup.py`, `engine/app/dictionary/resolve.py` · **Read:** A5.3, A3.2
- **Build:** `/lookup` combining langpack token → lemma → dictionary chain steps 1–2 → examples from history → seenCount.
- **Done when:** clicking any word in the 6 fixture episodes shows a gloss in the configured help language.

### 3C — Vocabulary model
- **Owns:** `engine/app/learning/vocab.py`, `engine/app/subtitles/stages/50_annotate.py`, `engine/app/api/routes/{words,vocab}.py` · **Read:** A8
- **Build:** word states, promotion rules, `vocab.changed` events, the `annotate` pipeline stage, `token_override` (merge/split), `/vocab`.
- **Done when:** changing a word's state recolors it everywhere live; overrides persist.

### 3D — Mining
- **Owns:** `engine/app/media/clips.py`, `engine/app/learning/cards.py`, `engine/app/api/routes/cards.py` · **Read:** A8, A3.1, A12.3 D2
- **Build:** card creation from local media (ffmpeg clip with padding → Opus; frame → WebP), card templates.
- **Done when:** pressing Q creates a card with audio + image in < 1 s.

### 3E — Review
- **Owns:** `engine/app/learning/srs.py`, `engine/app/api/routes/review.py`, `apps/desktop/src/screens/review` · **Read:** A8
- **Build:** FSRS scheduling, review UI with clip playback, "Watch in context", daily limits per language.
- **Done when:** a 50-card review session works; scheduling tests pass.

### 3F — Vocabulary screen
- **Owns:** `apps/desktop/src/screens/vocab` · **Read:** A9.3, A10 · **Depends on:** 3C's `/vocab` via mock
- **Build:** searchable/filterable table, bulk state edits, per-language tabs.
- **Done when:** 50k rows filter in < 100 ms.

### 3G — Library + import + processing jobs
- **Owns:** `apps/desktop/src/screens/library`, `engine/app/jobs/kinds/process_media.py`, `engine/app/api/routes/media.py` · **Read:** A7, A3.2 · **Depends on:** 3C's `annotate` stage via stub
- **Build:** add folder/file, watch folders for new files, "process media" job (extract subtitles → parse → tokenize → store), progress UI.
- **Done when:** adding a folder of 10 episodes processes them in the background with visible progress.

### 3H — General settings + Offline mode
- **Owns:** `apps/desktop/src/screens/settings/{general,languages,hotkeys,panel,offline}` (uses 2A's `/settings` and 2E's `/offline/status`) · **Read:** A9.3, A3.2, A13
- **Build:** learning languages, help language + per-target overrides, hotkeys, panel appearance, Offline mode toggle, offline readiness view (from `/offline/status`) with "Download everything for offline".
- **Done when:** changing the help language re-renders lookups; Offline mode blocks all network jobs; readiness view lists missing assets per feature.

**Phase 3 exit:** you can study a local episode end-to-end **with networking disabled** (watch → look up → mine → review), verified by the desktop offline end-to-end test (§A13.3).

---

## Phase 4 — Local AI layer (all parallel)

### 4A — ASR service
- **Owns:** `engine/app/ai/backends/asr.py`, `engine/app/jobs/kinds/transcribe.py` · **Read:** A4.3, A7, A12.4 M1–M3, Spike 0D
- **Build:** faster-whisper backend in the AI worker (batch with word timestamps, VAD, hallucination filters), "generate subtitles" job, auto-sync via Whisper alignment.
- **Done when:** a 45-min episode with no subtitles gets a timed track on this machine; offline.

### 4B — MT backend + pre-translation
- **Owns:** `engine/app/ai/backends/mt.py`, `engine/app/jobs/kinds/translate.py`, `engine/app/subtitles/stages/60_translate.py` · **Read:** A4, A7, A12.4 M6 · **Depends on:** 4C's LLM backend via `ModelBackend` stub (only for the LLM translation option)
- **Build:** CTranslate2 NLLB backend; "translate track" job that prefers aligned human tracks; LLM translation when the profile allows; `session.cueUpdate` for late lines.
- **Done when:** every fixture episode gets an English translation track before playback; switching the help language to de/ru/vi re-translates.

### 4C — LLM backend + Explain/Ask
- **Owns:** `engine/app/ai/backends/llm.py`, `engine/app/api/routes/explain.py`, `packages/side-panel/src/tabs/ask` · **Read:** A4, A3.2, A9.1, A12.4 M5/M7
- **Build:** llama.cpp server process management (GPU layers from placement), streaming, prompt templates per mode, ai_cache.
- **Done when:** Explain streams in < 2 s to first token with the default model; offload models work and show speed.

### 4D — Definition chain steps 3–4
- **Owns:** `engine/app/dictionary/ai_chain.py` · **Read:** A5.3 · **Depends on:** 4C's LLM backend via stub
- **Build:** English-pivot translation with context, LLM contextual definition, source labels, caching.
- **Done when:** every target/help pair gives a definition for 100 random words.

### 4E — Models settings + setup wizard (real)
- **Owns:** `apps/desktop/src/screens/settings/models`, `apps/desktop/src/screens/setup` · **Read:** A4.4, A9.3, A13
- **Build:** connect 2G UI to real `/hardware`, `/models`, downloads with progress, re-detect, "new hardware" prompt, per-feature model selection; wizard steps "download everything for offline" and "install browser connection" (native host).
- **Done when:** a fresh install on this machine picks Low defaults automatically. Greyed options explain why. Changing a model takes effect without restarting.

**Phase 4 exit:** the full AI feature set works **in the no-network harness** on 4 GB VRAM; profile switching tested via simulated hardware.

---

## Phase 5 — Extension + YouTube (all parallel)

### 5A — Capture layer
- **Owns:** `packages/adapters/capture/{hook,classify,tracks}` · **Read:** A6.2, A6.3 (rows 1, 3, 8), A12.1 E7/E8/E13, Spike 0A
- **Build:**
  - MAIN-world fetch/XHR hook (document_start, every frame, low detectability).
  - Subtitle-like response classifier, manifest detector (m3u8/mpd), `<track>`/`textTracks` reader.
  - postMessage → isolated script → background.
- **Done when:** captured responses from fixtures and from 3 live sites arrive in the background worker with frameId + URL.

### 5B — Frame bridge + session manager (extension side)
- **Owns:** `apps/extension/src/background/session`, `packages/adapters/capture/bridge`, `engine/app/hub/sessions_ext.py` · **Read:** A2, A3.2, A6.3 row 1, A12.1 E4/E5, A12.6 C2
- **Build:** frame tree tracking, video-frame ↔ top-frame ↔ side panel routing, one engine session per main video, PlaybackState forwarding, reconnect.
- **Done when:** a video inside a nested cross-origin iframe is controllable from the side panel.

### 5C — YouTube site adapter
- **Owns:** `packages/adapters/sites/youtube` · **Read:** A6.4, A7, A12.2 Y1/Y3, Spike 0O · **Depends on:** 5A capture + 5B bridge via stubs
- **Build:** caption list, json3 capture, auto vs. human tracks, translation track preference, hide native captions, media id = video id, SPA navigation handling.
- **Done when:** 10 videos across 6 languages show the correct tracks; navigating between videos switches sessions correctly.

### 5D — Browser side panel host (+ pop-out fallback)
- **Owns:** `apps/extension/src/sidepanel`, `apps/extension/src/popout` · **Read:** A9.1, A9.2, A12.1 E12 · **Depends on:** 5B bridge via stub
- **Build:** `<SidePanel/>` host bound to the active tab's session, `PlayerControls` via the bridge, hotkeys (commands API + in-page listener), "Activate on this tab" button; pop-out window host if Brave lacks sidePanel (spike 0K).
- **Done when:** the full panel feature set from Phase 3/4 works on YouTube.

### 5E — Tab A/V capture, PCM stream + mining in the browser
- **Owns:** `apps/extension/src/offscreen/modules/{ringbuffer,pcm-stream,clip}`, `apps/extension/src/background/activate.ts`, `packages/adapters/capture/screenshot`, `engine/app/hub/audio_in.py` · **Read:** A8, A12.1 E1–E3/E10, Spike 0B
- **Build:**
  - Activation flow (`Alt+L`/toolbar → stream ID → offscreen), capture **audio + video track** (video track idle until OCR asks for it), AudioContext playback so the tab stays audible.
  - 60 s ring buffer; clip cut by cue times; `captureVisibleTab` cropped to the video rect; upload to `/cards`.
  - **`audio.pcm` streaming to the engine** (16 kHz mono) on request. 6D, 6E and 6F all build on this in parallel.
- **Done when:** mining on YouTube creates cards with correct audio + image; the engine receives a clean PCM stream on request; tab audio stays audible.

### 5F — Save for offline (strategy 1: yt-dlp by page URL)
- **Owns:** `engine/app/media/download/{framework,ytdlp}.py`, `engine/app/jobs/kinds/{download,ytdlp_update}.py`, `engine/app/api/routes/downloads.py`, `packages/side-panel/src/dialogs/save-offline` · **Read:** A6.5, A12.2 Y2, A13
- **Build:** download job framework (resumable, quality picker, progress, subtitle saving, "waiting for network" state, link to media) + strategy 1 (yt-dlp by URL) + weekly yt-dlp update job. Strategies 2–3 plug into the same framework in 6J.
- **Done when:** "Save" on a YouTube video lets you watch it in the desktop player with networking off, with progress and cards kept.

**Phase 5 exit:** YouTube study fully works in Brave on CachyOS; a saved YouTube video is studied end-to-end offline in the desktop player.

---

## Phase 6 — Any site, including unofficial streaming sites (all parallel)

### 6A — Player adapters
- **Owns:** `packages/adapters/players/<player>/` (one sub-stream per player possible) · **Read:** A6.3, A6.4
- **Build:** html5 (baseline), jwplayer, videojs, plyr, hlsjs, dashjs, artplayer, dplayer: tracks, controls, hide native subtitles, fullscreen interception.
- **Done when:** each adapter passes tests on a local fixture page using that player, plus 1 real site.

### 6B — HLS/DASH subtitle extraction
- **Owns:** `packages/adapters/capture/manifests`, `engine/app/subtitles/segmented.py` · **Read:** A6.3 row 3, A7
- **Build:** parse master playlists for subtitle renditions, fetch segments from within the frame, stitch and dedupe.
- **Done when:** fixture HLS with segmented VTT produces one clean track.

### 6C — Main-video detection + ad resistance
- **Owns:** `packages/adapters/capture/main-video` · **Read:** A6.3 row 5
- **Build:** scoring heuristic, re-evaluation on events, manual "This is the video" picker, ignoring ad players.
- **Done when:** on 5 unofficial sites, the correct video is picked after pre-rolls without user action in ≥ 4.

### 6D — Media identity
- **Owns:** `engine/app/subtitles/identity.py`, `engine/app/api/routes/media_link.py`, `apps/extension/src/offscreen/modules/fingerprint` · **Read:** A6.3 row 6, A12.6 C4, Spike 0J · **Depends on:** 5E `audio.pcm` (merged)
- **Build:** title/episode parsing (multi-language: "EP 3", "第3集", "3화", "Folge 3", "Серия 3", "Tập 3"), fingerprint confirmation, manual linking.
- **Done when:** the same episode on 2 mirrors resolves to one media item with shared tracks/cards/progress.

### 6E — Bring-your-own subtitles + auto-sync
- **Owns:** `packages/side-panel/src/dialogs/source-picker/byo`, `engine/app/subtitles/autosync.py`, `engine/app/api/routes/autosync.py` · **Read:** A6.2 tier 3, A7 · **Depends on:** 5E `audio.pcm` (merged)
- **Build:** drag a file into the panel or pick one from the local subtitle folder; auto-sync to tab audio (speech activity, or Whisper alignment if loaded); manual offset.
- **Done when:** an out-of-sync file aligns to within ±300 ms automatically.

### 6F — Live Whisper (Tier 4)
- **Owns:** `engine/app/ai/live_asr.py` · **Read:** A4.4, A6.2, A12.4 M3/M4, Spike 0D · **Depends on:** 5E `audio.pcm` (merged), 4A ASR backend (merged)
- **Build:** WhisperLiveKit on the `audio.pcm` stream, VAD, live cues to the panel via `session.cueUpdate`; the track is saved so a rewatch is exact; "re-transcribe whole episode later" job.
- **Done when:** a subtitle-less episode shows live target-language lines with ≤ 3–4 s delay on this machine (see A12.4 M4).

### 6G — Burned-in subtitle OCR + blur mask
- **Owns:** `engine/app/ai/backends/ocr.py`, `apps/extension/src/offscreen/modules/ocr-frames`, `apps/extension/src/content/blur-mask` · **Read:** A6.3 row 4, A12.4 M8, A12.1 E10, Spike 0I · **Depends on:** 5E video track (merged)
- **Build:** frame sampling from the tab stream, auto-detect the subtitle region, OCR → "ocr" track (used as translation), dedupe repeated frames, optional blur mask element over the detected region.
- **Done when:** English hardsubs become a usable translation track aligned to the Whisper target track.

### 6H — Study layout
- **Owns:** `apps/extension/src/layout` (generic engine + `layout/overrides/<host>.css` for unofficial sites) · **Read:** A9.2, A6.3 row 10, A12.1 E11, Spike 0C
- **Build:** generic layout (browser-window fullscreen, enlarge video/iframe, shadow-DOM panel), override files for unofficial hosts, hotkey F, exit handling. Known sites supply their own `studyLayout()` inside their site adapter (5C for YouTube, 6I for official sites).
- **Done when:** works on YouTube + 5 unofficial sites + Bilibili.

### 6I — Free official site adapters
- **Owns:** `packages/adapters/sites/{bilibili,ardzdf,niconico,rutube}` (one sub-stream per site possible) · **Read:** A6.4, A9.2
- **Build:** subtitle formats, title/episode metadata, `studyLayout()` per site.
- **Done when:** one episode per site studied end-to-end.

### 6J — Stream downloader for unofficial sites (strategies 2–3) + test corpus
- **Depends on:** 5F framework (merged); 6B manifest parser (same phase: start with strategy 2 + header capture, add strategy 3 once 6B merges) · **Owns:** `apps/extension/src/download`, `engine/app/media/download/{headers,ingest,remux}.py`, `fixtures/sites/` · **Read:** A6.5, A6.3, A12.1 E9, A12.3 D1–D4, Spike 0L
- **Build:**
  - Header/cookie capture per stream request.
  - Strategy 2 (yt-dlp/ffmpeg with captured headers).
  - Strategy 3 (in-frame segment fetcher → `/media/ingest` WS → prefix stripping, AES-128 decrypt, remux).
  - Automatic fallback on 403/410, EME detection that disables download on DRM pages.
  - "Test corpus mode" that saves fixture bundles.
- **Done when:**
  - 5 unofficial sites (different embed hosts/players) download complete, playable episodes with their subtitles, and the downloads link to the online media item.
  - At least 3 fixture bundles replay offline in adapter tests.

**Phase 6 exit:** on any site with a `<video>` (official or unofficial), you get a usable target-language track through some tier, and the panel, lookup and mining work. Non-DRM streams from those sites can be downloaded for offline study.

---

## Phase 7 — Learning intelligence and polish (all parallel)

| ID | Workstream | Owns | Read | Done when |
|---|---|---|---|---|
| 7A | Comprehension score + Words tab + library ranking | `engine/app/learning/comprehension.py`, `packages/side-panel/src/tabs/words`, library badge component | A8 | Scores on all library items; "learn these first" works |
| 7B | Seeding known words (frequency bands, placement quiz) | `engine/app/learning/seed.py`, `apps/desktop/src/screens/setup/steps/seed` | A8 | New language seeded in < 3 min |
| 7C | Listening modes + auto-pause + A-B loop polish | `packages/side-panel/src/modes/*`, `packages/side-panel/src/controls` | A9.1 | All modes on all 3 hosts |
| 7D | Stats screen | `apps/desktop/src/screens/stats`, `engine/app/api/routes/stats.py` | A8 | Known words over time, watch minutes, reviews, lookups/min charts |
| 7E | Hardening (**after 7A–7D merge**) | Cross-cutting fixes only, via small PRs to the owning folders | A2, A13 | Engine RAM < 1.5 GB without models; panel CPU < 5% during playback; crash recovery; **full offline end-to-end test** (§A13.3) passes on a local file and a downloaded episode |

---

## Phase 8 — Scale-up and extras (all parallel, pick as needed)

| ID | Workstream | Notes |
|---|---|---|
| 8A | **DRM sites** (Viki, Netflix) | Brave's Widevine (enable when prompted); site adapters; tabCapture audio; thumbnail instead of screenshot. Downloading stays disabled on DRM pages. |
| 8B | **LAN compute node** | The engine in `--worker` mode on a big-GPU machine; the main engine sends ASR/MT/LLM jobs over LAN (token auth); worker models appear in the registry as "remote" with their own availability. Still no internet needed. |
| 8C | **Windows build** | WASAPI notes, paths, NSIS installer, CUDA on Windows |
| 8D | **More backends** | vLLM/ExLlamaV2 for High/Ultra, ROCm (AMD), Apple Metal (if ever needed) |
| 8E | Anki export/sync | .apkg + AnkiConnect |
| 8F | Language extras | Pitch accent (ja), stress dictionary (ru), Hán-Việt (vi), grammar-pattern tracking |
| 8G | Pop-out panel window | Second-monitor panel connected through the engine |

---

## Testing strategy (applies to every workstream)
- **Unit tests** in the owning package. **Contract tests** run against both the mock and the real engine.
- **Fixtures:** subtitle files per format, recorded network responses (HAR excerpts) per site/player, gold token sets per language, short media clips.
- **Offline test:** the engine suite runs in a no-network namespace (`unshare -rn`) except explicitly marked download tests; desktop offline end-to-end at Phase 3, 5 and 7 exits (§A13.3).
- **Hardware simulation:** `ENGINE_FAKE_HW=cpu|low|mid|high|ultra` for availability/scheduling tests.
- **Adapter checks:** Playwright with the extension loaded against local fixture pages; optional nightly run against live sites (expect breakage, alert only).

## Risk register
| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Sites/players change and break adapters | Certain | Medium | Player adapters cover many sites; Tiers 2–4 fall back automatically |
| Unofficial sites: malware, aggressive ads, anti-extension tricks | High | Medium | Separate Brave profile with Shields Aggressive; untrusted-data handling; tab-level capture tiers don't depend on the page |
| Brave Shields breaks a player or the capture hook | Medium | Low | Per-site Shields toggle; Chromium + uBO Lite fallback (spike 0K) |
| Download URLs expire / referer-locked / disguised segments | High | Medium | Start immediately, captured headers, in-frame segment fetch fallback, prefix stripping |
| Disk usage from downloads + test corpus | Medium | Low | Quality cap, per-folder size display, "delete watched" cleanup |
| Burned-in subtitles only | High (on unofficial sites) | Medium | Whisper target track + OCR translation track + blur mask |
| 4 GB VRAM limits quality | High | Medium | Dictionary-first, NLLB bulk MT, offload models, LAN compute node later |
| RAM pressure (16 GB) with browser + offloaded LLM | Medium | Medium | 6 GB RAM reserve in availability rules; unload idle models |
| Tokenizer quality (vi/zh) | Medium | Medium | Gold sets, user overrides |
| Chrome/Brave platform changes (LNA, MV3, sidePanel) | Medium | High | Native messaging fallback channel; panel works in 3 hosts + pop-out; spikes 0K/0M re-run on browser updates |
| YouTube anti-bot changes (pot tokens, JS challenges) | High | Medium | Capture the player's own requests; weekly yt-dlp auto-update + Deno |
| CUDA library version conflicts in one Python env | Medium | Medium | No torch/paddle; one CUDA stack (CUDA 12 + cuDNN 9 wheels) pinned with ctranslate2 |
| Scope creep | Very high | High | Phase gates; Phase 8 is pick-as-needed |

---

## Appendix: research sources (2026-12-12)
- Chrome extensions: [tabCapture](https://developer.chrome.com/docs/extensions/reference/api/tabCapture) · [offscreen](https://developer.chrome.com/docs/extensions/reference/api/offscreen) · [WebSockets in service workers](https://developer.chrome.com/docs/extensions/how-to/web-platform/websockets) · [service worker lifecycle](https://developer.chrome.com/docs/extensions/develop/concepts/service-workers/lifecycle) · [webRequest](https://developer.chrome.com/docs/extensions/reference/api/webRequest) · [content scripts manifest](https://developer.chrome.com/docs/extensions/reference/manifest/content-scripts) · [sidePanel](https://developer.chrome.com/docs/extensions/reference/api/sidePanel)
- Local Network Access: [Chrome blog](https://developer.chrome.com/blog/local-network-access) · [LNA guide](https://developer.chrome.com/docs/modern-web-guidance/guides/security/local-network-access) · [chromium-extensions thread](https://groups.google.com/a/chromium.org/g/chromium-extensions/c/pUDh8RiTjJk)
- captureVisibleTab quota: [chromium-extensions thread](https://groups.google.com/a/chromium.org/g/chromium-extensions/c/sQUlaHXjlhY)
- Brave sidebar report: [Brave community](https://community.brave.app/t/open-extension-in-sidebar-not-working-as-expected/545426)
- Fullscreen: [MDN Fullscreen API guide](https://developer.mozilla.org/en-US/docs/Web/API/Fullscreen_API/Guide) · [Permissions-Policy fullscreen](https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Feature-Policy/fullscreen)
- YouTube pot: [youtube-transcript-api #592](https://github.com/jdepoix/youtube-transcript-api/issues/592) · [DEV article](https://dev.to/jamhimself/why-your-youtube-transcript-scraper-started-returning-empty-strings-and-how-to-fix-it-in-2026-20ed) · [OpenCLI PR](https://github.yxlr123.workers.dev/jackwener/OpenCLI/pull/1499)
- yt-dlp JS runtime: [OSnews](https://www.osnews.com/story/143423/yt-dlp-will-soon-require-a-full-js-runtime-to-overcome-youtubes-js-challenges/) · [Gigazine](https://www.gigazine.net/gsc_news/en/20251113-yt-dlp-required-deno-javascript-runtime) · [yt-dlp #15012](https://github.com/yt-dlp/yt-dlp/issues/15012)
- FFmpeg HLS pickiness: [patch](https://ffmpeg.org/pipermail/ffmpeg-devel/2025-January/338725.html) · [trac #11435](https://ffmpeg.org/pipermail/ffmpeg-trac/2025-April/073339.html) · [allowed_segment_extensions split](https://ffmpeg.org/pipermail/ffmpeg-cvslog/2025-May/148425.html)
- Codecs: [Chromium audio/video](https://www.chromium.org/audio-video/) · [media-dev thread](https://groups.google.com/a/chromium.org/g/media-dev/c/WzBq6R0s68Y)
- Electron/Wayland/NVIDIA: [Electron Wayland tech talk](https://electronjs.org/blog/tech-talk-wayland) · [Arch forum](https://bbs.archlinux.org/viewtopic.php?id=306352) · [NVIDIA forum](https://forums.developer.nvidia.com/t/problems-with-wayland-ubuntu-gbm-pixmap-scanout-sharedimage/349768.md) · [KDE bug 499426](https://bugs.kde.org/show_bug.cgi?id=499426)
- Whisper: [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [VRAM benchmark](https://www.runpod.io/articles/guides/best-gpu-for-whisper) · [faster-whisper #1030](https://github.com/SYSTRAN/faster-whisper/issues/1030) · [Whisper-Streaming paper](https://arxiv.org/html/2307.14743) · [WhisperLiveKit](https://pypi.org/project/whisperlivekit/)
- MT/LLM: [NLLB-600M model card](https://huggingface.co/facebook/nllb-200-distilled-600M/blob/main/README.md) · [NLLB CT2 int8](https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8) · [YanoljaNEXT-Rosetta-4B](https://huggingface.co/yanolja/YanoljaNEXT-Rosetta-4B-2511) · [LLM MT scaling study](https://arxiv.org/html/2602.11961v1) · [small-model MT study](https://arxiv.org/html/2603.11510)
- OCR: [VideOCR](https://github.com/timminator/VideOCR) · [videocr-PaddleOCR](https://github.com/devmaxxing/videocr-PaddleOCR)
- Packaging: [PyTorch + PyInstaller size](https://discuss.pytorch.org/t/how-to-reduce-the-size-of-the-pytorch-package-after-using-pyinstaller-with-d-option-resulting-in-a-3gb-size-for-the-torch-file/194822) · [ctranslate2 on PyPI](https://pypi.org/project/ctranslate2)
- Language data: [KRDict Open API](https://krdict.korean.go.kr/eng/openApi/openApiRegister) · [kodict (opendict download)](https://docs.rs/crate/kodict/0.2.0/source/README.md) · [wiktextract](https://www.github.com/tatuylonen/wiktextract) · [wty language docs](https://docs.rs/crate/wty/0.8.2/source/docs/language.md) · [Vietnamese tokenizer benchmark](https://huybik.github.io/Word-Tokenizer-Benchmark) · [VnCoreNLP paper](https://arxiv.org/abs/1801.01331v2) · [SudachiDict-core](https://pypi.org/project/SudachiDict-core/) · [Kiwi paper](https://accesson.kr/kjdh/v.1/1/109/43508)

