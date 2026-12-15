# Architecture

LanguageCaptions helps you learn a language from video. It shows interactive subtitles: hover a word to see its
meaning, save it, review it later with spaced repetition. It works on any website through a browser extension, and
on local files through a desktop app. All processing (dictionary, speech recognition, translation, the AI assistant)
runs **locally** on your machine.

For the toolchain and day-to-day maintenance see [MAINTAINING.md](MAINTAINING.md). The original detailed spec is
[`PRODUCTION_PLAN.md`](../PRODUCTION_PLAN.md); section numbers such as "§A5.3" in code comments refer to it.

## The big picture

```
 ┌──────────────── Browser (Brave / Chromium) ─────────────────┐     ┌──────────── Desktop app (Electron) ───────────┐
 │  apps/extension (WXT, MV3)                                  │     │  apps/desktop                                  │
 │   content script ── finds the video, captures subtitles,    │     │   main process ── starts the engine, pairs     │
 │                     draws on-video subtitles (overlay)      │     │   renderer (React) ── library, player, review, │
 │   background worker ── owns the engine connection           │     │                       vocabulary, stats, setup │
 │   side panel ── <SidePanel/> from packages/side-panel       │     │   player screen ── <SidePanel/> + VideoSubs    │
 └──────────────────────────┬──────────────────────────────────┘     └──────────────────────┬────────────────────────┘
                            │  HTTP + WebSocket on 127.0.0.1, bearer token                   │
                            └───────────────────────────┬────────────────────────────────────┘
                                                        ▼
                    ┌──────────────────────── engine/ (Python, FastAPI) ────────────────────────┐
                    │ api/routes  ── REST: /api/v1/...      hub ── live study sessions over WS  │
                    │ subtitles   ── parse → clean → detect → tokenize → annotate → translate   │
                    │ langpacks   ── ja zh ko vi de ru tokenizers + readings                    │
                    │ dictionary  ── dict.db lookup chain (+ LLM fallback)                      │
                    │ jobs        ── background queue (transcribe, translate, download, ...)    │
                    │ media       ── library folders, import, downloads (yt-dlp), transcoding   │
                    │ learning    ── vocabulary, cards, FSRS reviews, stats                     │
                    │ ai          ── faster-whisper, NLLB, RapidOCR (worker), llama-server      │
                    │ store       ── SQLite (engine.db) + migrations                            │
                    └───────────────────────────────────────────────────────────────────────────┘
```

Three rules hold the system together:

1. **The engine owns all data and all heavy work.** The apps are views. The extension's content script never talks
   to the engine directly; only the background worker does.
2. **Contracts are the single source of truth.** Every type that crosses the engine ⇄ app boundary is a JSON
   Schema in `contracts/schema/`. `pnpm codegen` turns them into TypeScript (`packages/shared-types/src/generated`)
   and Pydantic (`engine/app/contracts/generated`). Generated code is never edited by hand.
3. **Extension points are auto-discovered folders, not registry files.** Drop a file into the right folder and it is
   picked up (see "How things are wired" below). This keeps features independent.

## Repository layout

| Path | What it is | Language |
|---|---|---|
| `engine/` | Local server: API, subtitle pipeline, dictionary, AI, jobs, database | Python 3.12+ |
| `engine/native-host/`, `engine/app/native_host/` | Chrome native-messaging host, so the extension can find and pair with the engine | Python |
| `data-pipeline/` | `dictpipe`: builds `dict.db` from Wiktionary (kaikki), JMdict, CEDICT, etc. | Python |
| `contracts/` | JSON Schemas (`schema/`), the codegen script (`codegen/run.mjs`), exported `openapi.json` | JSON, Node |
| `apps/desktop/` | Electron desktop app (main, preload, React renderer) | TypeScript, React |
| `apps/extension/` | Browser extension (WXT, Manifest V3) | TypeScript, React |
| `packages/shared-types/` | Generated contract types + `CONTRACT_VERSION` | TypeScript |
| `packages/engine-client/` | Typed HTTP/WS client, engine discovery, cue lookup helpers | TypeScript |
| `packages/side-panel/` | The study panel (transcript, word lookup, Ask, settings, readings), shared by both apps | TypeScript, React |
| `packages/ui-kit/` | Buttons, tabs, drawers, theme | TypeScript, React |
| `packages/adapters/core` | `PlayerAdapter` / `SiteAdapter` interfaces + module discovery helper | TypeScript |
| `packages/adapters/capture` | Finds videos, players and subtitle tracks/manifests on web pages | TypeScript |
| `packages/adapters/sites/*` | Per-site adapters (YouTube, official subtitles) | TypeScript |
| `tools/mock-engine/` | Fixture-backed fake engine for UI development and tests | TypeScript |
| `fixtures/` | Sample episodes, subtitles and API responses used by tests and the mock engine | JSON, SRT/VTT |
| `scripts/` | `launch-desktop.sh` (desktop shortcut), `offline-test.sh` (no-network test run) | Bash |
| `apps/desktop/scripts/package.mjs` | Builds installers (Windows NSIS, Linux AppImage) with the engine bundled | Node |
| `.github/workflows/` | CI: TypeScript, engine, offline engine, Linux AppImage (`ci.yml`); Windows tests + installer (`windows.yml`) | YAML |

## Engine (`engine/app/`)

Entry point: `app/main.py` (`uv run python -m app.main --port 0`). It binds **127.0.0.1 only**, prints
`{"host","port","pid"}` on stdout, and writes the discovery file `$XDG_RUNTIME_DIR/lla/engine.json`.
`app/api/app.py` builds the FastAPI app.

| Folder | Responsibility |
|---|---|
| `api/routes/` | One module per feature, each exposing `router`; all are mounted automatically under `/api/v1`. `ws.py` is the WebSocket. |
| `auth.py` | Pairing: a 6-digit code (in `<data>/pairing_code`) is exchanged at `POST /pair` for a bearer token (hashed in `<data>/tokens.json`). |
| `net.py` | The **only** way the engine reaches the network. Offline mode makes it refuse everything; jobs then wait for the network instead of failing. |
| `hub/` | Live study sessions: one per playing video. Routes playback state, tracks and events between engine and clients over WS. `handlers/` adds watch-time and playback logging. |
| `subtitles/` | Subtitle pipeline. `stages/NN_name.py` run in number order: `10_parse`, `20_clean`, `30_detect_language`, `40_tokenize`, `50_annotate` (marks known/unknown words), `60_translate`. Also alignment, auto-sync, OCR'd tracks and storage. |
| `langpacks/<lang>/` | Per-language tokenizer, lemma, reading and inflection notes (interface in `base.py`). |
| `dictionary/` | Word lookup chain (below). |
| `jobs/` | Background job queue (`core/queue.py`, worker processes in `core/process.py`). Each job type is `kinds/<kind>.py`. |
| `media/` | Library folders, importing, identity (fingerprinting), downloads via yt-dlp (one generic path for every site, see MAINTAINING.md "Downloads"), transcoding for playback, audio clips, moving to Trash. |
| `learning/` | Vocabulary states, cards, FSRS scheduling (`srs.py`), activity, daily goal and seed words; `training.py`: subtitle search, word lines + audio clips, almost-understood sentences, dictation, saved phrases, frequency ranks. |
| `export/` | Anki deck export (genanki). |
| `ai/` | Local models: registry (`registry.yaml`), hardware detection, VRAM scheduler, model downloads, the AI worker process, `llama_server.py`, LLM tasks (definitions, Ask). |
| `store/` | SQLite `app.db` access (`db.py`, `repos.py`), migrations (`migrations/NNNN_*.sql`), settings, file paths. |
| `plugins/` | Small `setup(ctx)` modules run at startup that wire features together (AI cache, auto-sync, watch folders, subtitle processing, yt-dlp updates). |
| `contracts/` | Generated Pydantic models + `CONTRACT_VERSION`. |
| `cli.py` | Developer commands. |
| `tools.py` | Finds the external programs (ffmpeg, llama-server, Java) and reports them at `GET /tools` (Settings → Extras). |

### Language packs

| Code | Tokenizer | Reading shown in the UI |
|---|---|---|
| `ja` | SudachiPy (+ sudachidict-core) | Katakana reading → hiragana furigana or Hepburn romaji (converted in the panel) |
| `zh` | jieba, OpenCC for script variants | pypinyin, tone marks |
| `ko` | kiwipiepy | Revised Romanization, stored in `token.reading` |
| `vi` | VnCoreNLP (py-vncorenlp) word segmentation; underthesea | none (Latin script) |
| `de` | spaCy `de_core_news_md`, compound-split | none |
| `ru` | spaCy `ru_core_news_sm`, pymorphy3 | Latin transliteration (done in the panel) |
| `en` | help language only: used for definitions and UI, not studied | |

A token's `(lang, lemma, reading, pos)` is the key of a vocabulary item (`lexeme` table). Changing how a language
pack produces lemma or POS changes which saved words match, so treat that as a data migration.

### Word lookup chain (`dictionary/`)

1. **Bilingual dictionary** in `dict.db` (JMdict, CEDICT, HanDeDict, …), in the help language.
2. **Wiktionary** entries (from kaikki.org) in `dict.db`.
3. **Pivot**: only English glosses exist → the LLM translates them into the help language.
4. **LLM**: nothing found → contextual definition from the LLM.

Steps 3–4 are cached in the `ai_cache` table and are skipped when no LLM is installed. Results are then ordered
by how the word is used in the sentence (`resolve.rank_by_pos`). `dict.db` is read-only and built by
`data-pipeline`; the engine only reads it.

### AI runtime (`ai/`)

| Role | Model | How it runs |
|---|---|---|
| ASR (speech → subtitles) | faster-whisper (small … large-v3, int8) | AI worker process (one CUDA context) |
| MT (translation) | Line by line with context: Hy-MT2 or a Qwen3 GGUF (llama.cpp), or Gemini with the user's own key (online, opt-in; a busy or rate-limited model moves to a lighter Gemini model, then to local). Fallback: NLLB (CTranslate2) | `llama-server` / Gemini API / AI worker process (`ai/translators.py`) |
| OCR (burned-in subtitles) | RapidOCR (ONNX) detector with a recognizer per script: PP-OCRv5 (Chinese/Japanese, Korean, Cyrillic, Latin) or VietOCR (Vietnamese), fetched on first use | Engine process (CPU) |
| LLM (Ask, definitions) | Qwen3 GGUF via llama.cpp | separate `llama-server` process |

Model servers and AI workers end with their engine (parent-death signal on Linux, a job object on Windows), so a
crash or force-quit never leaves GPU memory held.

`registry.yaml` lists every model, its files, size and VRAM needs. `hardware.py` profiles the machine,
`availability.py` decides GPU / partial offload / CPU, and `scheduler.py` keeps loaded models within the VRAM budget.
Models are downloaded on demand into `<data>/models` (Settings → Models). `llama-server` is **not** bundled; it must
be on `PATH` or set via `LLA_LLAMA_SERVER`.

### Database

`<data>/app.db` (SQLite). Tables: `media`, `media_alias`, `subtitle_track`, `subtitle_line`, `lexeme`,
`user_word`, `token_override`, `card`, `review_log`, `job`, `ai_cache`, `settings`, `device_profile`,
`activity_day`, `word_event`. Schema changes are new files in `store/migrations/` (applied in order at startup).

## Contracts and the API

- Schemas: `contracts/schema/*.json`. Version: `contracts/schema/version.json`, mirrored in
  `packages/shared-types/src/index.ts` and `engine/app/contracts/__init__.py`. Apps refuse an engine with a
  different major contract version.
- REST under `/api/v1`, plus one WebSocket for sessions and job/progress events. `contracts/openapi.json` is
  exported from the running app (`engine/app/api/export_openapi.py`).
- Clients use `packages/engine-client` (`client.ts`), never raw `fetch`.

## Pairing and discovery

- **Desktop app**: in the installed app the engine runs from a Python environment that `uv sync` builds on first
  start (see MAINTAINING.md, "Windows build"). From the repo, the Electron main process (`apps/desktop/src/main/engine-launcher.ts`) starts the engine as a
  child process (`LLA_ENGINE=real` by default; `mock` or `--mock` for the fixture engine), reads the pairing code, pairs, and restarts
  it with back-off if it crashes. The renderer gets the URL and token over IPC (`src/shared/ipc.ts`, preload).
- **Extension**: the background worker asks the native-messaging host (`com.lla.engine`) for the discovery file
  and to pair on its behalf (same OS user, so no code needs typing). Without the host the user types the code in
  the extension options. Token is kept in `chrome.storage.local`.

## How a video becomes interactive subtitles

**Browser:**
1. `apps/extension/src/content` finds the main video (`packages/adapters/capture`, site adapters) and captures
   subtitle tracks/manifests from the page (MAIN-world hooks in `src/main-world`).
2. The background worker (`background/session/manager.ts`) opens one engine session per tab's main video, uploads
   the captured subtitles and forwards playback time.
3. The engine runs the subtitle pipeline and pushes processed tracks (tokens, lemmas, readings, known/unknown,
   translation) to the session.
4. The side panel (`<SidePanel/>`) shows the transcript and lookup; it computes the **ActiveLine** (current cue,
   its tokens, readings, styling) and sends it to the content script, whose overlay (`content/overlay`) draws the
   on-video subtitles.
5. No subtitles? The tab's audio can be captured (offscreen document, `offscreen/modules`) and transcribed live.

**Desktop:**
1. The Library screen lists folders under the library dir (`~/Videos/Language Library`). Import, download
   (yt-dlp, saves the original-language subtitles too) and delete (to Trash) go through `/library` and
   `/downloads` routes.
2. Opening a video starts a session; existing subtitle files, embedded tracks or a **transcribe** job (Whisper)
   supply the cues. The spoken language comes from the player's picker or is detected and saved on the media.
3. The player screen renders the same `<SidePanel/>` and draws the ActiveLine itself (`screens/player/VideoSubs.tsx`).
4. **Translate ahead** (Library button or a card's ⋯ menu) queues one `prepare` job per video: subtitles first when
   there are none (Whisper), then the translation, saved for later and offline viewing. A download uses the saved
   subtitles of the page it came from (identity group). Jobs run one at a time; the sidebar shows background work
   from any screen and the Library lists it with Cancel.

Because both apps render `packages/side-panel`, a panel fix applies to both. The on-video subtitles have two
renderers (extension overlay and desktop `VideoSubs`) that must be kept in step.

## Side panel package (`packages/side-panel/src`)

| File / folder | Purpose |
|---|---|
| `SidePanel.tsx` | Root component; builds `PanelContext`, computes the ActiveLine and subtitle style |
| `Header.tsx` | Language pickers, readings options, panel and on-video size sliders |
| `CueText.tsx` | Renders one cue as clickable tokens, with furigana/pinyin/romanization |
| `reading.ts` | Reading logic: kana → hiragana/romaji, Cyrillic → Latin, ruby placement |
| `LookupDrawer.tsx` | Word details, save, mark known |
| `tabs/<name>/` | Panel tabs (transcript, Ask, …), auto-discovered via `registry.ts` |
| `modes/`, `dialogs/` | Study layouts and dialogs |
| `hotkeys.ts` | Keyboard shortcuts |
| `types.ts` | `PanelSettings`, `ActiveLine`, `SubStyle` (shared with both overlays) |
| `testing/` | Test helpers (fake engine context) |

## How things are wired (auto-discovery)

| To add… | Put a file at… | It must export |
|---|---|---|
| An engine API route | `engine/app/api/routes/<feature>.py` | `router` (FastAPI `APIRouter`) |
| A background job type | `engine/app/jobs/kinds/<kind>.py` | `KIND` and `handler(payload)` |
| A subtitle pipeline stage | `engine/app/subtitles/stages/<NN>_<name>.py` | `STAGE` |
| Startup wiring | `engine/app/plugins/<name>.py` | `setup(ctx)` |
| A language | `engine/app/langpacks/<code>/` | `PACK` (a `LanguagePack`, see `base.py`) + `assets.yaml` |
| A side-panel tab | `packages/side-panel/src/tabs/<name>/index.tsx` | default `TabDefinition` (`registry.ts`) |
| Extension background module | `apps/extension/src/background/plugins/<x>/index.ts` | `setup(ctx)` / default |
| Extension content feature | `apps/extension/src/content/<feature>/index.ts` | default `(ctx)` |
| Offscreen module | `apps/extension/src/offscreen/modules/<m>/index.ts` | default `OffscreenModule` |
| Site adapter | `packages/adapters/sites/<site>/` | `SiteAdapter` |
| Desktop settings page | `apps/desktop/src/renderer/src/screens/settings/<page>/` | `section` (`settings/index.tsx`) |

## Desktop app (`apps/desktop/src`)

- `main/` — Electron main process: window, engine launcher, pairing, settings store, launch flags (GPU/ozone).
- `preload/` — exposes a small, typed IPC API to the renderer.
- `renderer/src/` — React app. `screens/` = library, player, review, practice, vocabulary, stats, settings, setup
  (first-run wizard: hardware, languages, models, downloads, dictionaries, known words, browser). `lib/` = engine
  hook, routes, languages (`langs.ts`), settings. `components/` = shared widgets (e.g. `Activity.tsx`, the sidebar's
  background-work indicator). Settings sections can be opened by link: `#/settings?section=models`.
- `shared/ipc.ts` — IPC types shared by main and renderer.

## Extension (`apps/extension/src`)

- `entrypoints/` — WXT entry files (background, content, main-world, offscreen, options, popup, sidepanel).
- `background/` — engine connection, message router, native discovery, sessions, activate, plugins.
- `content/` — isolated-world content script: video detection, overlay subtitles, blur mask, ingest, site helpers.
- `main-world/` — script in the page's own JS world to hook players and subtitle requests.
- `offscreen/` — audio capture (ring buffer) for live transcription.
- `sidepanel/` — hosts `<SidePanel/>`; panel settings are saved in `chrome.storage.local`.
- The manifest is defined in `wxt.config.ts`; see `apps/extension/README.md` for loading it.
