# Maintaining LanguageCaptions

What the system runs on, which languages and tools each part uses, and how to build, test, change and fix each
part. For how the parts fit together read [ARCHITECTURE.md](ARCHITECTURE.md) first.

## What it runs on

| | |
|---|---|
| OS | Linux (developed on CachyOS / Arch; paths follow XDG: `~/.local/share`, `$XDG_RUNTIME_DIR`) and Windows 10/11 x64 (installer built in CI; data in `%LOCALAPPDATA%\lla`). See [Windows build](#windows-build). |
| Browser | Brave (primary) or any Chromium browser (Chrome, Edge), Manifest V3. |
| GPU | Optional. NVIDIA + CUDA 12 speeds up Whisper, NLLB and the LLM; everything also runs on CPU. Developed on an RTX 3050 4 GB, so models are sized to fit small VRAM. |
| System tools | `ffmpeg` (required: audio extraction, transcoding), `fpcalc` (audio fingerprints), Java (VnCoreNLP for Vietnamese), `llama-server` from llama.cpp (optional: Ask and AI definitions). |
| Network | Only for downloads (models, dictionary sources, yt-dlp videos). Everything else works offline. |

## Languages and main libraries

| Part | Language | Main libraries / tools |
|---|---|---|
| Engine (`engine/`) | Python ≥ 3.12, managed with **uv** | FastAPI + uvicorn, Pydantic 2, SQLite, faster-whisper, CTranslate2 (NLLB), RapidOCR (ONNX), yt-dlp, py-fsrs, genanki; language tools SudachiPy, jieba, pypinyin, OpenCC, kiwipiepy, py-vncorenlp, underthesea, spaCy, pymorphy3, lingua |
| Dictionary builder (`data-pipeline/`) | Python, uv | `dictpipe` CLI over kaikki.org Wiktionary, JMdict, KANJIDIC2, CEDICT, HanDeDict |
| Desktop app (`apps/desktop/`) | TypeScript, React 19 | Electron, electron-vite, Vitest |
| Extension (`apps/extension/`) | TypeScript, React 19 | WXT (MV3), Vitest |
| Shared packages (`packages/*`) | TypeScript | React, tsc / Vite, Vitest |
| Contracts (`contracts/`) | JSON Schema, Node script | codegen → TypeScript + Pydantic |
| Scripts, CI | Bash, GitHub Actions YAML | |

JS tooling: Node ≥ 20, **pnpm 10** (pinned in `package.json`; run through `npx --yes pnpm@10` if not installed),
TypeScript, ESLint. Python tooling: uv, pytest, ruff, mypy.

## First-time setup

```bash
npx --yes pnpm@10 install
```

```bash
(cd engine && uv sync)
```

```bash
npx --yes pnpm@10 build
```

Then build the dictionary (below) and start the desktop app with `scripts/launch-desktop.sh`. Models are
downloaded from inside the app (first-run wizard, or Settings → Models).

For the LLM features install llama.cpp. On Arch/CachyOS:

```bash
sudo pacman -S llama-cpp ggml-cuda
```

Or point `LLA_LLAMA_SERVER` at a `llama-server` binary.

## Everyday commands (from the repo root)

| Task | Command |
|---|---|
| Build all TS packages and apps | `npx --yes pnpm@10 build` |
| Typecheck / lint / test (TS) | `npx --yes pnpm@10 typecheck` · `lint` · `test` |
| One package only | `npx --yes pnpm@10 --filter @lla/side-panel test` |
| An app plus everything it depends on | `npx --yes pnpm@10 --filter "@lla/desktop..." build` |
| Engine tests / lint / types | `cd engine && uv run pytest && uv run ruff check . && uv run mypy app tests` |
| Engine tests without network | `bash scripts/offline-test.sh` |
| Regenerate contract code | `npx --yes pnpm@10 codegen` |
| Check generated code is current | `npx --yes pnpm@10 codegen:check` |
| Run the engine by itself | `cd engine && uv run python -m app.main --port 0` |
| Run the fake engine | `npx --yes pnpm@10 --filter @lla/mock-engine start` (port 47100, token `mock-token-dev`) |

All of these must stay green before pushing; CI runs the same set.

## Data and configuration

| Location | Contents |
|---|---|
| `~/.local/share/lla/`, Windows `%LOCALAPPDATA%\lla\` (`LLA_DATA_DIR`) | `app.db` (all user data), `dict.db` (dictionary), `models/`, `assets/`, `media/` (playback cache), `pairing_code`, `tokens.json` |
| `~/Videos/Language Library/` (`LLA_LIBRARY_DIR`) | The desktop library: one folder per show/collection |
| `$XDG_RUNTIME_DIR/lla/engine.json`, Windows `%LOCALAPPDATA%\lla\run\engine.json` (`LLA_RUNTIME_DIR`) | Discovery file: where the running engine listens |
| `~/.config/…` (Electron userData) | Desktop window/launch settings |
| `chrome.storage.local` | Extension token and panel settings |

Back up `app.db` to keep vocabulary and review history. Everything else can be rebuilt or downloaded again.

Useful environment variables (all optional):

| Variable | Effect |
|---|---|
| `LLA_DATA_DIR`, `LLA_LIBRARY_DIR`, `LLA_RUNTIME_DIR`, `LLA_MODELS_DIR`, `LLA_ASSET_DIR` | Move the folders above |
| `LLA_DICT_DB` | Use a different `dict.db` |
| `LLA_ENGINE=mock` | Desktop app uses the fake engine (same as `--mock`) |
| `LLA_LLAMA_SERVER` | Path to `llama-server` |
| `LLA_OFFLINE=1` | Start in Offline mode (no network at all) |
| `LLA_FORCE_NO_CUDA=1`, `LLA_FAKE_HW` | Pretend there is no GPU / fake a hardware profile (testing) |
| `LLA_WATCH_FOLDERS=0`, `LLA_WATCH_INTERVAL` | Turn off / tune the library folder poller |
| `LLA_YTDLP_AUTO_UPDATE=0` | Don't update yt-dlp weekly |
| `LLA_DE_MODEL`, `LLA_RU_MODEL`, `LLA_RU_SPACY` | Override spaCy models for German / Russian |
| `LLA_VAAPI`, `LLA_OZONE`, `LLA_DISABLE_GPU_COMPOSITING` | Electron video/graphics flags |
| `LLA_ALLOWED_EXTENSION_IDS`, `LLA_EXTRA_ORIGINS`, `LLA_DEV_TOKEN`, `LLA_PAIR_CODE` | Auth/CORS overrides for development and tests |

Grep the code for the exact name (`grep -rn LLA_X engine apps`) before relying on one.

## Maintaining each part

### Contracts (`contracts/`)

Any type shared between engine and apps lives here.

1. Edit or add `contracts/schema/<Name>.json`.
2. Run `npx --yes pnpm@10 codegen`. This rewrites `packages/shared-types/src/generated` and
   `engine/app/contracts/generated`.
3. For a breaking change, bump `CONTRACT_VERSION` in all three places: `contracts/schema/version.json`,
   `packages/shared-types/src/index.ts` and `engine/app/contracts/__init__.py`.
4. Rebuild the TS packages and fix the type errors.

Never edit generated files by hand: CI fails if they differ from codegen output.

### Engine (`engine/`)

- **New endpoint**: add `app/api/routes/<feature>.py` with `router = APIRouter(...)`; it is mounted automatically.
  Request/response models come from `app.contracts`. Add a test in `engine/tests/`.
- **New background job**: add `app/jobs/kinds/<kind>.py` with `KIND` and `handler(payload)`. Long jobs report
  progress through the job context; jobs that need the network go through `app.net` so Offline mode works.
- **Database change**: add `app/store/migrations/NNNN_<what>.sql` with the next number. Never edit an applied
  migration.
- **Subtitle pipeline**: stages run in file-number order from `app/subtitles/stages/`. Keep each stage pure:
  track in, track out.
- **Dependencies**: `cd engine && uv add <pkg>` (dev tools: `uv add --dev`). Commit `pyproject.toml` and `uv.lock`.
- **Tests**: tests must not need the network. Mark ones that do with `@pytest.mark.download`; they are skipped by
  default and in `offline-test.sh`.

### Language packs (`engine/app/langpacks/<code>/`)

Each pack exposes `PACK`, an object implementing `LanguagePack` from `base.py` (`tokenize`, `reading`,
`inflection_note`, `normalize`, `group`), plus `assets.yaml` listing what it needs. Tests go in
`langpacks/<code>/tests/`.

To add a language:

1. Create the pack folder and tests.
2. Add the code to `TARGET_LANGS` in `data-pipeline` and rebuild `dict.db`.
3. Make sure the ASR/MT models in `engine/app/ai/registry.yaml` list it.
4. Add it to the language lists in the desktop app (`renderer/src/lib/langs.ts`, setup wizard) and the panel.
5. If it uses a non-Latin script, add a reading rule in `packages/side-panel/src/reading.ts` and tests in
   `packages/side-panel/test/reading.test.ts`, and an OCR recognizer for its script in `registry.yaml`.

Readings (`ReadingMode`): off, above new words (default), when pointing at a word (hover / keyboard focus), above
every word, instead of the text. The same modes are in the side panel, on the video (player bar switch) and on review
cards (Review bar, kept in localStorage).

Be careful changing the lemma or POS a pack outputs. Saved words are keyed by `(lang, lemma, reading, pos)`, so
existing vocabulary would stop matching.

### Dictionary (`data-pipeline/` → `dict.db`)

```bash
cd data-pipeline && uv run dictpipe build --sample
```

- `--targets ja,zh --editions en,de` limits languages; `--full` builds everything (multi-GB downloads).
- Output goes to `$LLA_DATA_DIR/dict.db`. Sources and pinned versions are in `assets.yaml` and
  `sources.lock.json`.
- After a rebuild restart the engine and spot-check lookups in a few languages.
- Order of meanings shown to the user is decided in the engine (`engine/app/dictionary/service.py`,
  `resolve.py`), not here.
- **Japanese pitch accent** comes from Kanjium's `accents.txt` (CC BY-SA 4.0, source `pitch-ja`) into the
  `dict_pitch` table. An existing dict.db gets it without a rebuild: `uv run dictpipe add-pitch` (downloads the 3 MB
  file, adds the table in place; restart the engine). The engine shows it only when the table exists
  (`DictionaryService.pitch()`), as `DictEntry.pitch` (downstep positions); the panel draws it (`<Pitch/>`).
- **Frequency ranks** (`dict_freq`, OpenSubtitles word lists) are copied per word into app.db's `lexeme_freq`
  the first time they're needed (`training.rank_lexemes`), and again after dict.db is rebuilt.

### Training (`engine/app/learning/training.py`, `activity.py`)

Everything here works without AI models, from the stored subtitle lines, their tokens and the word states.

| Feature | Engine | Desktop |
|---|---|---|
| Daily goal | `GET/PUT /goal`; points per kind of study in `GOAL_POINTS` (`activity.py`), target in `settings.user.dailyGoal` | `GoalBar` on Review, Practice, Stats |
| Search subtitles | `GET /lines/search?q=&lang=` (LIKE over `subtitle_line.text`) | Practice → Search subtitles |
| A word in your videos | `GET /lines/word/{lemmaId}` (lines whose tokens hold the lemma id); audio `GET /clips/{mediaId}/audio?startMs&endMs` (ffmpeg cut, cached under `<data>/media/cache/clips`) | Vocabulary → ▶ |
| Almost understood | `GET /lines/almost-understood?lang=`: lines with exactly one unknown word (learning/known/ignored don't block; grammar bits in `NOT_A_TARGET` are skipped), most frequent words first | Practice → Almost understood (saves a cloze card) |
| Dictation | `GET /practice/dictation?lang=` (card audio + lines of local videos; each item has a `gap`: the word to blank, a learning word first, else the rarest known one, never grammar bits or names), `POST /practice/result` | Practice → Dictation: "Fill the gap" (line shown, one word missing: any word can be chosen, learning words first, otherwise nouns/verbs/adjectives/adverbs 70% of the time; type it, with dictionary form accepted, one near miss fixable and hints, or choose from 4 as in Clozemaster; 🐢 slower replay as in Duolingo; save the line as a cloze card); "Whole line" typed or built from word tiles ("tap what you hear", Duolingo; tiles are written words where the language uses spaces, else tokens); Practice → Radio plays lines hands-free, then shows text and translation (Clozemaster Radio) or "Whole line"; Review → "Type what you hear" |
| Phrases | `POST/GET/DELETE /phrases` (lexemes with pos `saved-phrase`) | Panel: select words in the current line → "＋ Save" (also makes a cloze card); highlighted everywhere |

A downloaded copy is its own media row linked to the streamed original (`identity.link`, "offline_copy"); the
subtitles stay on the original, so lines and new cards take their file from `identity.local_file` / `LOCAL_SQL` (own
file, else a linked copy's).

Translations shown with a line: a human help-language track first; a machine translation is made per sentence and
split over that sentence's cues, so panels and training screens show the whole sentence
(`translate.sentence_translations`). Korean/Japanese lines rarely carry full stops: new translations group cues by
sentence-final endings too (`FINAL_ENDING`, track origin `GROUPING_V2`); older `mt` tracks are read back with the
grouping they were made with. Re-translate a video (Player → "Translate to …") to get the better grouping.

Line-by-line translation with context (`app/ai/translators.py`, Settings → Translation): when the user picked Gemini
(own API key, online) or the selected MT model runs on llama.cpp (Hy-MT2 `mt-hymt2-*`, or a chat LLM), every cue is
translated as its own line, 30 numbered lines per request with the 6 lines before (and their translations), the 3
after and the title as background. Tracks made this way have origin `BY_LINE …` and are shown line by line (no
sentence grouping). Gemini replies are a JSON array checked against the line count; a failed window (offline,
429 quota, wrong count) falls back to the local translator. Before that, a 503/429/500/504 or 404 from Gemini retries the chosen model once after 3 s, then tries each `GEMINI_BACKUPS` model once (lighter Flash-Lite first; each model has its own demand and free quota); update that list when Google retires models, else NLLB per line. The Gemini key lives in
`<data>/secrets/gemini.key` (0600, env `LLA_GEMINI_KEY` overrides) and is never returned by the API
(`GET /translation` only says `hasGeminiKey`). Hy-MT2 entries in `registry.yaml` go from 1.8B Q4 (≈1 GB) to 7B Q8
(≈7.4 GB); hardware defaults: low → 1.8B Q4, mid → 7B Q4, high → 7B Q8. NLLB stays for CPU-only machines.

Translate ahead (Library button, card menu; `app/media/prepare.py`, `POST /library/prepare`, `GET /library/ready`):
queues one `prepare` job per video (folders mean every video inside). A job runs Whisper first when the video has no
subtitles (if asked), then `translate_media`, so the saved track is ready for later, offline too. The kind sets
`ONE_AT_A_TIME`, which the job queue honours (never two of that kind at once: they share the GPU); queued jobs
survive restarts. `/library/ready` gives each video's badge: translated, older (a sentence-MT track that a context
translator could redo; only when one is selected), subtitles, none or busy. Both use the subtitles of the whole identity group
(`sessions.group_tracks`), so a download linked to the page it came from uses that page's saved subtitles. When a
video still needs speech-to-text and its (detected) language is not one the user learns, the job stops with a message
and the Whisper track is removed; known-language videos are skipped up front (`otherLanguage`). The job runs inside
`runtime.best_quality()`: speech-to-text and translation use the strongest installed model of the selected kind that
still runs fully on the GPU (on a 4 GB card: Whisper large-v3 int8 instead of turbo, Hy-MT2 1.8B Q8 instead of Q4).
Live subtitles keep the selected models, which are picked so Whisper and the translator fit the GPU together.

OCR of burned-in subtitles (`runtime.ocr`, `subtitles/ocr_track.py`) picks the text recognizer by subtitle language:
PP-OCRv5 Chinese/Japanese (kana too), Korean, Cyrillic (Russian) and Latin (German) from the registry
(`ocr-ppocrv5-*`), and VietOCR (`ocr-vietocr`, ONNX encoder + step decoder in `ai/backends/vietocr.py`, about
150 MB) for Vietnamese, which reads each line box found by the detector. The detector and the PP-OCRv4
Chinese/English recognizer ship inside `rapidocr_onnxruntime` and are used until the language's recognizer is
downloaded, which OCR queues itself the first time it runs for that language (not in Offline mode). The angle
classifier is off (subtitles are upright; it turned Korean lines upside down). Word boxes are joined into rows
left to right, boxes read twice are dropped (`backends/ocr._rows`), and each cue keeps the reading seen in most
frames. The PP-OCRv5 detector was tried and read worse than the bundled v4 one (split and reordered words), so it is
not used. On noisy JPEG test frames: Korean, Chinese, Russian, German 100%, Japanese 99%, Vietnamese 98%.
`LLA_OCR_TEST_MODELS=<models folder>` runs the real-recognizer test in `tests/test_ocr_langs.py`.

The extension sends whole video frames; `subtitles/ocr_region.py` finds where the subtitles are: rows near the
horizontal centre whose text keeps changing at one height (3 different texts, or 2 after 40 frames; logos and signs
keep their text and never win). Until then the bottom 60% of each frame counts; afterwards only that band (plus room
for a second line) is read, the band is returned with each frame and the extension moves the blur mask there. After
about 3 minutes with nothing in the band it looks again.

Grammar patterns (`learning/grammar.py`, route `/grammar`, desktop screen Grammar): a short list per studied language,
each a regular expression over the line's text. Counts are distinct lines of non-MT subtitle tracks; your status is in
prefs (`grammar:<id>`). Cards list the patterns of their sentence. To add a pattern, add a `_p(...)` line and a case
to `tests/test_grammar.py`; check it against real lines first (it is easy to match too much, e.g. 습니까 is a question,
not 니까 "because").

Card translations (`learning/card_translation.py`): older sentence-MT tracks split one translation over several
subtitle lines, and mining a short line saved the whole merged sentence. A card whose translation equals the merged
translation of its line's group gets its own line translated again (job `card_translation`, queued when the card is
made and, for existing cards, at engine start by `plugins/cards.py`).

Cards carry `lang`, `tokens` (the sentence tokenized, with readings and the user's word states, read only) and
`gloss` (the word's first dictionary meanings), used for readings on review cards, to find a conjugated word for the
cloze gap (그렇다 in "그럴 리가요") and to highlight it. The answer side lists the word (form used here, reading,
meaning) and the sentence translation under separate labels.

Duplicate subtitle tracks (`subtitles/dedupe.py`): a track with the same language, kind and distinct lines as one
already stored for the video is not stored again (`ingest_and_store` returns the stored one); duplicates already in
the database are removed at engine start, keeping the copy a machine translation was made from.

Model servers and AI workers end with their engine even when it is killed: the worker watches its parent
(`worker._exit_with_parent`), llama-server is started with `llama_server.spawn_tied` (Linux parent-death signal from
a long-lived thread; Windows kill-on-close job object). Leftovers used to keep their GPU memory.

App volume (`renderer/src/lib/volume.ts`, slider at the bottom of the sidebar) applies to every <audio>/<video> the
app plays, independent of the system volume.

Audio is the whole line: a single word can't be cut out without word timings, which only a speech model gives.
Streamed videos have no local file, so their lines have no audio here (cards keep the audio captured when saved).
Review renders cards by template (`ReviewView.tsx`): sentence, listening, word (word first), cloze (word blanked).

### AI models (`engine/app/ai/`)

- Models are declared in `registry.yaml` (id, role, languages, files with sizes/hashes, VRAM estimates).
- Adding or upgrading a model means adding an entry. Users then download it in Settings → Models, which keeps old
  models until they are deleted.
- Whisper quality knobs (voice-activity thresholds) are in `ai/backends/asr.py`.
- Live subtitles (`ai/live_asr.py`) are rough (short chunks). When live subtitles stop and a video file of that
  episode is on this computer (the media itself or a linked download), a whole-episode `transcribe` job is queued
  (`queue_full_transcribe`) so a rewatch gets the full-quality transcript.
- LLM prompts (definitions, Ask) are in `ai/llm_tasks.py`.
- Subtitle translation prompts (numbered lines with context) are in `ai/translators.py`. Compared on 60 Korean lines
  of a drama (December 2026, 4 GB GPU): Hy-MT2 1.8B Q4 took 34 s against 59 s for Qwen3-4B Q4 and wrote more natural,
  more often correct everyday lines, but got names and titles wrong more often (e.g. 오대인 "Lord O" became
  "The Great Emperor"). Hy-MT2 is the default translation model with a GPU (1.8B on low, 7B on mid/high profiles);
  Qwen3 is the better pick when names matter more.
- If GPU memory runs out, check `scheduler.py` (VRAM budget) and `availability.py` (GPU/offload/CPU rules).
- **Another computer at home (8B), Settings → Home network.** On the strong computer, "Let other computers use this
  one" (`ai/share.py`, prefs `share_compute`) starts a second server on the first free port from 8765 (up to 8774) (`create_share_app`: only
  `/worker/*`, `/pair`, `/health`, with its own code and tokens in `<data>/share/`, so pairing over the network never
  reaches this engine) and answers discovery probes on UDP 8765 (each start has an id, so a computer reached through Wi-Fi and cable is
  listed once). The other computer sends broadcasts and, for networks of up to 1024 addresses, a probe to every
  address too (some firewalls drop replies to broadcasts). On Windows SO_REUSEADDR is not used and "port
  unreachable" replies are ignored. The other computer lists what answers
  (`/remote-worker/discover`), the user picks it and types the 6-digit code; `ai/remote.py` then sends the ticked work
  (speech recognition, translation, LLM) there while it answers, else uses its own model (retried after a minute).
  Only private/link-local addresses are accepted; the worker stays reachable in Offline mode. The page shows the
  firewall command (ufw/firewalld) or the Windows/macOS prompt to accept. Traffic is plain HTTP at home (audio and
  subtitle text included). Without the app: `uv run python -m app.main --worker --port 8765` (engine folder; no
  discovery answer, no discovery file; models come from the same data folder).

### Downloads (`engine/app/media/downloads.py`)

The downloader has **no per-site code**: every site goes through the same path, and yt-dlp (1,800+ supported
sites plus a generic page scanner) does the site-specific part. Keep it that way. A broken site is fixed by
updating yt-dlp, not by adding special cases here.

**The panel's Download button** (`apps/extension/src/sidepanel/downloadChain.ts`) tries every way, easiest first,
and moves to the next when one fails (at once, or when its engine job fails): (1) the host's original file, for
hosts whose download page hands one out (`app/media/hosts.py`: FlixCloud), (2) the engine download below,
(3) the site's own Download button or the host's download page (`hostdl`), (4) saving in the page (the player's
lists, a capture from the player, or the stream's segments). DRM, or an in-page save that paused, stops it. The
**In-browser** button runs (4) alone. The chain runs in a per-tab `SaveController`, not in the component, so the
panel redrawing (the page's session changing) doesn't lose it. The one exception to "no per-site code" is
`hosts.py`, which only reads a link the host's own download page gives out.

**Subtitles the page lists besides the stream.** Many players get their tracks from the site (an API answer turned
into `<track>` elements) while the stream has none. The extension gathers every frame's `<track>` elements and inline
player data plus the subtitle files the tab loaded (`src/download/pagesubs.ts`; seek-bar previews and numbered
subtitle pieces left out) and sends them as `DownloadRequest.subtitles`, or as the in-page save's subtitle files. The
engine (`app/media/pagesubs.py`) fetches the wanted languages (through a site proxy's real address with the proxy's
referrer first) and writes `<mediaId>.<lang>.vtt` sidecars before the video is named. `norm_lang` reads labels as
sites write them (`Japanese (SDH)`, `chinese (simplified)`, `nob`), so labelled tracks in other languages are left
out. The parser refuses thumbnail-preview tracks (every line a picture link), whatever path brought them.

1. **What to fetch.** `POST /downloads` with strategy `url` (a page URL, from the app or the extension) or
   `captured` (the extension saw the browser play a stream: HLS/DASH/MP4, recognised by URL *or* by
   Content-Type, with the request headers the site needed). For `captured`, the page is tried first (title,
   subtitles, best quality), then the stream, then plain ffmpeg with the browser's headers. Strategy `ingest`
   (segments fetched inside the page) is the last resort for HLS streams that only play in the browser; see
   "Segment-by-segment downloads" below.
2. **Which video on the page.** `pick_video()`: a page with several videos (ads, teasers, a series) comes back as a
   "playlist"; the longest entry wins. Live streams are refused with a clear message.
3. **Which format.** `DEFAULT_QUALITY` + `FORMAT_SORT`: best video + best audio (or the best single file), up to
   1080p, H.264/AAC/MP4 preferred, never HEVC (Chromium can't play it).
4. **Subtitles** are a second, best-effort pass, chosen by `pick_subtitles()` with one rule for every site:
   tracks the site provides in the video's own language, the study languages (all 7 the app supports while none
   is chosen) or the help language, however the
   site labels them (`ja`, `jpn`, `ja-JP`, `Japanese`: `norm_lang()`), plus tracks with no language label;
   automatic captions only as originals (`en`, `en-orig`, `pt-BR`), never machine translations (`ja-en`).
   A subtitle that fails never fails the download. Segmented subtitles (HLS WebVTT, DASH) are joined by yt-dlp.
5. **Errors** are turned into plain language by `FRIENDLY_ERRORS` (sign-in needed, region-locked, removed, DRM,
   no video on the page, HTTP 403). On HTTP 403 the download is retried once, impersonating Chrome (curl_cffi).

What makes "all sites" work:

| Need | How |
|---|---|
| YouTube's player code (JS challenges) | `yt-dlp-ejs` + a JavaScript runtime. `js_runtimes()` uses deno/node/bun/quickjs from PATH, or `LLA_NODE`: the installed desktop app passes its own Electron binary (run as Node), so every install has one |
| Bot protection / TLS fingerprinting | `curl_cffi` (yt-dlp's `curl-cffi` extra) for impersonation |
| Sites that need an account | Settings → General → "Downloads: use my sign-ins" (`user.downloads.cookiesFrom`; yt-dlp `cookiesfrombrowser`). Off by default; cookies are read locally only |
| Sites that change often | yt-dlp updates itself weekly (`jobs/kinds/ytdlp_update.py`) |

Not supported on purpose: DRM-protected streams (Netflix, Disney+, many paid services; some Vimeo videos), and
live streams while they are live.

**Segment-by-segment downloads** (strategy `ingest`, `apps/extension/src/download/` + `engine/app/media/ingest.py`).
The extension reads the HLS master playlist (`parseMaster()`), picks the best variant ≤1080p and also the
playlists the site keeps separate: the audio renditions of that variant (`#EXT-X-MEDIA TYPE=AUDIO`, `a` for the
default/selected track and `a1`..`a5` for additional dubs) and its WebVTT subtitle renditions (up to 12). It fetches
every segment in the page (`AES-128` decrypted there; `SAMPLE-AES` with HTTP/HTTPS keys passed as a local playlist +
keys for `ffmpeg` to decrypt offline) and uploads it with a track id: `v` video, `a`/`a1`… audio, `s0`… subtitles
(`POST /downloads/ingest/{id}/segments/{n}?track=`). The engine joins each track, muxes video + audio into one MP4
and writes complete subtitle tracks next to it as `<file>.<lang>.vtt` (`merge_webvtt()`: applies each segment's
`X-TIMESTAMP-MAP`, drops cues repeated across segments), which the library then imports as subtitle tracks.
Video and primary audio must be complete; secondary dubs and subtitle tracks that failed are simply left out.
Subtitle tracks follow the same language rule as above (`_wanted_langs()`): `begin()` gives other languages no
track id, so they are never fetched. Which playlist to fetch is decided in the page (`stream.pick` → `pickStream()`):
the master playlist when there is one, never a subtitle playlist. DASH goes through yt-dlp; MSE capture
(`content/capture/`) handles opaque/live MSE streams and falls back to `captureStream()` + `MediaRecorder` (`webm`)
on EME/DRM pages unless blocked by hardware HDCP.

Segments are fetched 4 at a time as fast as the site allows; playback only has to start so the extension sees
the playlist. **Resuming:** what reached the engine stays in `<library>/.downloading/.ingest/<id>/` (finished videos are moved to the library's top folder, named after the title) (no abort on
failure). Closing the tab or leaving the page pauses the save (`stoppedResult()`); when that page is opened again
and its stream plays, the background worker finds the unfinished download (`GET /downloads/ingest`, matched by
page URL without `#…`) and restarts it. `begin()` returns the same ingest when page and segment counts match and
lists what it already has (`received`), so only the missing segments are fetched. The audio must be the same
track, but the subtitle tracks may change between visits (`_merge_subtitles()`): they are matched by language,
name and length, not position, so `begin()` returns a `tracks` map from the extension's ids to the engine's;
new tracks get fresh ids and are fetched, and tracks no longer offered are still saved if they're complete. Unfinished downloads nobody
returns to are deleted after `KEEP_UNFINISHED_DAYS` (14).

**Checking sites** (real network, nothing downloaded):

```bash
cd engine && uv run python -m app.cli download-check <url> [<url> ...]
```

It prints what would be fetched (extractor, title, format) or the user-facing error. `tests/test_downloads_generic.py`
covers the generic path offline: a local web server serves a page with an embedded `<video>`, a direct file and an
HLS stream at a URL with no extension, and the real yt-dlp + download job runs against it; and an in-page
download with separate video, audio and subtitle segments through the real API and job.

Checked against real sites (December 2026): YouTube, Dailymotion, TED, Niconico, Rutube, Twitch VODs, Streamable,
SoundCloud (audio), Wikimedia Commons, Internet Archive, Vimeo embeds without DRM, plain MP4/HLS/DASH links and
pages with an HTML5 `<video>` all download. Bilibili (region-locked), Reddit and vimeo.com pages (sign-in) and DRM
videos fail with the matching message.

### Shared packages (`packages/`)

The apps import packages from their **built `dist/`**. After changing a package, rebuild it (or build an app with
`--filter "@lla/desktop..."`) or the app keeps the old code. The desktop launcher does this automatically.

- `side-panel` is shared by both apps; test changes in both.
- The on-video subtitle look is implemented twice: `apps/extension/src/content/overlay/index.ts` and
  `apps/desktop/src/renderer/src/screens/player/VideoSubs.tsx` (+ `styles.css`). Change both together.
- **Look of the desktop app**: one stylesheet, `apps/desktop/src/renderer/src/styles.css`, shared by Linux and Windows
  (same renderer bundle in both packages). Tokens at the top (`--bg`, `--bg-elev`, `--border`, `--accent`, `--ok`, `--bad`,
  `--radius`) follow light/dark via `light-dark()`. Patterns: `.page-head` (title + controls), `.pills` (tabs),
  card surfaces (`.lesson`, `.goal`, `.settings-body`, `.table-card`, stat tiles), `button.primary`. Sidebar icons:
  `components/NavIcon.tsx`, keyed by screen folder name (a new screen without an entry just has no icon).
- New panel tab: add `src/tabs/<name>/index.tsx` with a default `TabDefinition`.

### Desktop app (`apps/desktop/`)

| Task | Command |
|---|---|
| Development with hot reload | `cd apps/desktop && npx --yes pnpm@10 dev` (`dev:mock` for the fake engine) |
| Run like the shortcut does | `scripts/launch-desktop.sh` |
| Build | `npx --yes pnpm@10 --filter "@lla/desktop..." build` |

- The menu shortcut `~/.local/share/applications/lla-desktop.desktop` runs `scripts/launch-desktop.sh`. That
  script rebuilds the app and its packages, then starts it.
- The engine is started by the app itself (`src/main/engine-launcher.ts`). If the app says the engine is down, run
  the engine by hand (above) to see the error.
- Screens live in `src/renderer/src/screens/<screen>/`. Settings pages are auto-discovered from `screens/settings/*/`.
- UI conventions (from a human-centred design pass against the NN/g usability heuristics and WCAG 2.2 AA): background
  work is always visible (sidebar `Activity`) and cancellable (`POST /jobs/{id}/cancel`); errors say what happened and
  link to the fix (e.g. "Open Settings → Models"); secondary text uses `--muted` (4.5:1 contrast) rather than
  opacity; every focusable element shows a focus ring; click targets are at least 24×24 px; menus are visible
  without hovering; animations stop under "reduce motion". Keep new screens to these.

### Extension (`apps/extension/`)

1. Build it:

   ```bash
   npx --yes pnpm@10 --filter "@lla/extension..." build
   ```

2. Load (once) or reload `apps/extension/dist/chrome-mv3` in `brave://extensions` (Developer mode → Load unpacked
   / the reload icon). Reload open video tabs afterwards.
3. Nothing to connect by hand: the extension's id is fixed (`likjfggeckcdpcncckocadmigfafcjna`, from the public
   `key` in `wxt.config.ts`, the same wherever the folder is), and the desktop app registers the native host for it
   when the engine starts (every installed Chromium-family browser, and a running browser started with
   `--user-data-dir`: it reads manifests only from `<that folder>/NativeMessagingHosts`; such folders are remembered
   in `<data>/native-host/profiles.json`). The extension then finds the engine and pairs by itself, and keeps its
   token when the engine restarts. The launcher the manifests point at is written to `<data>/native-host/`.
   **Settings → Browser** shows what is registered, takes another extension id (a copy with a different id), and
   shows the pairing code and engine address for pairing by hand (the engine keeps `127.0.0.1:41923` when that
   port is free, so a hand-paired extension survives restarts too). From a terminal instead:

   ```bash
   cd engine && uv run python -m app.native_host install --browser detected   # --ext-id <id> for another copy
   uv run python -m app.native_host status   # what is registered, as JSON
   ```

- The manifest (permissions, commands) is in `wxt.config.ts`. See `apps/extension/README.md` for the folder layout.
- Site-specific fixes belong in `packages/adapters/sites/<site>` or `packages/adapters/capture`, not in the
  content script.

### CI (`.github/workflows/`)

| Workflow / job | What it runs |
|---|---|
| `ci.yml` `typescript` | install, `codegen:check -- --git`, lint, build, typecheck, test |
| `ci.yml` `engine` | `uv sync`, ruff, mypy, pytest |
| `ci.yml` `engine-offline` | `scripts/offline-test.sh` in a network namespace |
| `ci.yml` `appimage` | fetches `uv` + `ffmpeg` (static), packages the Linux AppImage, uploads it as the `LanguageCaptions-Linux-AppImage` artifact |
| `windows.yml` `engine-windows` | engine pytest on Windows |
| `windows.yml` `typescript-windows` | build + test of all TS packages on Windows |
| `windows.yml` `installer` | fetches `uv` + `ffmpeg`, checks the engine environment builds, packages the NSIS installer, uploads it as the `LanguageCaptions-Windows-installer` artifact |

A red `codegen:check` means someone edited a schema without running codegen. Flaky engine tests are usually
timing: wait for the job or event instead of sleeping.

### Windows build

The same code runs on Windows; the few OS differences are isolated:

| Concern | Where | Windows behaviour |
|---|---|---|
| Data / runtime folders | `engine/app/store/paths.py`, `apps/desktop/src/main/pairing.ts`, `data-pipeline/src/dictpipe/cli.py` | `%LOCALAPPDATA%\lla`, discovery file in `<data>\run` |
| Delete to Trash | `engine/app/media/folders.py` `trash()` | Recycle Bin via `send2trash` |
| CUDA libraries | `engine/app/ai/cuda_libs.py`, `ai/runtime.py` | DLLs from the `nvidia-*` wheels' `bin/` added with `os.add_dll_directory` |
| Process liveness / stop | `paths.pid_alive`, `engine-launcher.ts` `kill()` | `psutil.pid_exists`; `taskkill /T /F` stops the engine with its AI worker and llama-server |
| Extension ⇄ engine link | `engine/app/native_host` | Manifest + `.cmd` launcher in `<data>\native-host`, registered under `HKCU\Software\<browser>\NativeMessagingHosts` |
| Network guard | `engine/app/net.py` | No `AF_UNIX` on Windows (looked up with `getattr`) |
| Stored file paths | `engine/app/media/folders.py` `_under()` | `media.local_path` uses the OS separator (`\` on Windows); folder queries match on `folder + os.sep` |
| CUDA wheel versions | `engine/pyproject.toml` | `nvidia-cublas-cu12` is pinned below 12.9.3 on Windows (that release has no Windows wheel) |
| Python version | `engine/.python-version` | Pins 3.13 so the installed app's `uv sync` never picks a Python some wheels don't support yet |

**Rules that keep it portable** (Windows CI enforces them):

- Always pass `encoding="utf-8"` to `read_text`, `write_text` and `open` in text mode, and
  `encoding="utf-8", errors="replace"` with `subprocess(..., text=True)`. Windows defaults to a legacy code page.
- Build paths with `pathlib` / `os.path.join` / Node `path.join`. Compare paths sent to clients with
  `.as_posix()`; never build or match stored paths with a hard-coded `/`.
- Don't use `os.kill(pid, 0)` (it kills the process on Windows), POSIX file modes or Unix sockets without an
  `os.name` check.
- In TS tests, build expected paths with `join(...)`, not string literals.
- Put new data or cache folders under `paths.data_dir()`; don't hard-code `~/.local/share`.

**How the installed app works.** `apps/desktop/scripts/package.mjs` packages the Electron app (from `out/`, built by
electron-vite) and puts the engine's Python source with `uv.lock` and `.python-version` in `resources/engine`, and
these programs in `resources/bin`:

| Program | Source (fetched by `windows.yml`) | Used for |
|---|---|---|
| `uv.exe` | astral-sh/uv latest release | building the engine environment, yt-dlp updates |
| `ffmpeg.exe`, `ffprobe.exe` | BtbN/FFmpeg-Builds `win64-gpl` | video/audio |
| `llama-server.exe` + `*.dll` | ggml-org/llama.cpp newest `bNNNN` release with a `bin-win-vulkan-x64` build (runs on NVIDIA, AMD and Intel GPUs; falls back to the CPU) | Ask, AI definitions |
| `jre/` | Eclipse Temurin 21 JRE (Adoptium API) | VnCoreNLP Vietnamese word splitter (loaded via pyjnius) |

The app puts `bin` and `bin/jre/bin` first on the engine's `PATH`, sets `JAVA_HOME` to `bin/jre` and
`LLA_BUNDLE_BIN` to `bin` (`engine-launcher.ts` `bundleEnv`). **Settings → Extras** (engine `GET /tools`,
`engine/app/tools.py`) shows each program: found or not, bundled or system, version, and an install command for
this OS when missing. The VnCoreNLP files themselves (~30 MB) still download with "Download everything" in
Settings → Offline. To upgrade a bundled program, re-run the `Windows` workflow (it always takes the latest
release) and ship the new installer.

On first start (and whenever an update changes `uv.lock`)
the app runs `uv sync` into `%LOCALAPPDATA%\lla\engine-env`; uv downloads the pinned Python and all libraries
(a few GB with CUDA, needs the network once). Then the engine runs from that environment
(`engine-launcher.ts`, `Bundle`). The app shows "starting" with the setup log meanwhile.

Build the installer:

- In CI: run the `Windows` workflow (push, or "Run workflow" in GitHub Actions) and download the artifact.
- On a Windows machine: `npx --yes pnpm@10 --filter "@lla/desktop..." build`, put the programs from the table above in
  `apps/desktop/vendor/win/bin` (Java unpacked as `jre/`), then `node apps/desktop/scripts/package.mjs --win`. Output:
  `apps/desktop/release/win/LanguageCaptions-Setup-<version>.exe`. Set the version with `LLA_VERSION`.
- The same script builds a Linux AppImage with `--linux` (`--dir` for an unpacked folder, handy for testing).

From a source checkout (and on Linux) these programs come from the system; Settings → Extras gives the install
command when one is missing. `LLA_LLAMA_SERVER` overrides which `llama-server` is used; `JAVA_HOME` which Java.

Connect the extension on Windows: desktop app **Settings → Browser** (paste the extension id), or from a terminal:

```bash
"%LOCALAPPDATA%\lla\engine-env\Scripts\python.exe" -m app.native_host install --ext-id <id>
```

The installer is not code-signed, so Windows SmartScreen warns on first run ("More info" → "Run anyway").

### Updating dependencies

| What | How |
|---|---|
| JS packages | `npx --yes pnpm@10 update -r`, then build, test and commit `pnpm-lock.yaml` |
| Python packages | `cd engine && uv lock --upgrade`, then the engine checks above |
| yt-dlp | Updates itself weekly when online (`jobs/kinds/ytdlp_update.py`). Bump it in `pyproject.toml` if sites break. |

## Troubleshooting

| Symptom | Where to look |
|---|---|
| Panel or app shows old behaviour after a change | A package `dist/` was not rebuilt; build with `--filter "<app>..."` |
| Extension can't reach the engine | Is the engine running (`$XDG_RUNTIME_DIR/lla/engine.json`)? Native host installed for this extension id? |
| "Pairing failed" | `~/.local/share/lla/pairing_code` changes after every pairing; re-pair from extension options |
| Ask / AI definitions do nothing | `llama-server` missing (Settings → Extras) or no LLM model downloaded (Settings → Models) |
| Vietnamese splits words badly | Java missing (Settings → Extras) or VnCoreNLP files not downloaded (Settings → Offline); it then falls back to underthesea |
| Words have no definitions | `dict.db` missing or built without that language |
| A site won't download | `uv run python -m app.cli download-check <url>` (engine folder). Sign-in → set the browser in Settings → General; otherwise let yt-dlp update (or `uv lock --upgrade-package yt-dlp`) |
| Whisper misses lines | VAD settings in `ai/backends/asr.py`; try a larger Whisper model |
| Wrong reading or tokenization for a word | That language's pack in `engine/app/langpacks/<code>`; romaji and transliteration in `packages/side-panel/src/reading.ts` |
| Mirror pages wrongly linked or not confirmed | `media/fingerprint.py` needs `fpcalc` (Chromaprint: `chromaprint` package on Arch, `libchromaprint-tools` on Debian/Ubuntu); it only runs while tab audio streams to the engine |
| Engine logs | Desktop: launch from a terminal (`scripts/launch-desktop.sh`) and read its output |

## Conventions

- Branch work happens on `iteration`; `main` is the stable branch.
- Comments reference `PRODUCTION_PLAN.md` sections (§A…) where behaviour is specified there.
- No secrets, tokens or personal data in commits; the engine stores tokens only as hashes.
- Prefer adding a file to an auto-discovered folder over editing a central list.
- Code must run on Linux and Windows; see the portability rules under [Windows build](#windows-build).
