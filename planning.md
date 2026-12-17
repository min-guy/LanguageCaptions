# Planning — Removing Download Limitations

Goal: Users can save videos for offline study from reanime.cz, Netflix, etc., even with Cloudflare and DRM. No more intentional refusals in the fetcher.

## Current Architecture (reference)
- `SaveOffline.tsx` → background `download.plan` / `download.ingest` → content script (`content/ingest/index.ts`) → `runIngest` in `download/fetcher.ts`
- All HTTP goes through plain in-page `fetch(url, { credentials: "include" })` — same cookies/origin as the player (strategy 3 from A6.5)
- Three current hard refusals in fetcher.ts:
  - Live streams (`pl.live`) at lines 50, 73
  - SAMPLE-AES / non-AES-128 segments at lines 52, 75 ("SAMPLE-AES/DRM streams can't be saved")
  - (Implicit) anything Cloudflare blocks → fetch throws

## Phases

### Phase 1 — Cloudflare Bypass for Segment Downloads 🔴 ACTIVE
**Symptom**: reanime.cz blocks the "download in bits" flow even though `fetchText`/`fetchBytes` run inside the page with `{ credentials: "include" }`. CF challenge passes on navigation, but segment fetches get blocked.

**Research questions (before coding)**:
1. Is it rate-limiting? The content script fires many small Range GETs in parallel (concurrency=4 default, ~50+ segments per video). Does reanime.cz have a per-path/per-cookie rate rule that trips on the burst pattern?
2. Are headers missing that CF checks for non-navigation requests? e.g., `Sec-Fetch-Dest: video`, `Purpose`, or replay of `__cf_chl_opt` / JS-challenge-derived tokens into each request header/cookie.
3. Does reanime.cz use Cloudflare Bot Management (JS challenge + beacon) on segment paths too, not just the player page? If yes, in-page fetch() already has the same cookies but CF might require `Sec-Fetch-*` headers to match a "browser-like" pattern per resource type.
4. Is there per-segment token signing (each segment URL has an expiry/hmac)? Then it's not really CF — it's the CDN. Need to inspect actual network traffic on reanime.cz to tell them apart.

**Likely fixes to try (in order)**:
- Add realistic `Sec-Fetch-*` / `Referer` headers to every segment fetch in content/ingest/index.ts:14–18 and :7 (`Referer` is the player page, `Sec-Fetch-Dest: video`, `Sec-Fetch-Site: same-site`).
- Lower concurrency (1 or 2) + small jitter between requests to look like a human browser's network stack rather than a parallel downloader.
- If CF returns 403 with a JS challenge on the segment path, route those specific fetches through the page's `document.createElement('iframe')` trick — no, simpler: if it's just headers, fix headers first and re-test. Only escalate to iframe/worker if needed.

**Acceptance test**: SaveOffline works end-to-end for a reanime.cz episode (Mashle ep 1 sub) without manual intervention, including audio + subs tracks.

---

### Phase 2 — Widevine / PlayReady DRM Support 🟡 NEXT
After CF is fixed, the next wall is that fetcher.ts throws on SAMPLE-AES/DRM segments. Netflix streams are Widevine EME; many sites use SAMPLE-AES with keys served out-of-band (not through EME).

**Research questions**:
1. Which protection mode do we actually need? 
   - **SAMPLE-AES + external key** (HLS, key fetched via HTTP): We already decrypt AES-128-CBC segments in `webDecrypt` at fetcher.ts:21–24 — but that's block-level CBC, not SAMPLE-AES. Need to add a SAMPLE-AES decryptor or offload to FFmpeg on disk post-ingest.
   - **Widevine EME (Netflix)**: The browser's MediaKeys instance holds the license keys; we cannot read them directly from JS. Options:
     a) Pipe playback through `MediaSource` + `EncryptedMediaExtension`, capture decrypted frames via canvas/WebCodecs decode — heavy but cleanest for Netflix-style streams.
     b) Hook EME key usage (requires patching or using a local WebRTC-based proxy). Complex, fragile across browsers.
   Recommendation: **support SAMPLE-AES first** (covers reanime.cz and most CDN sites), then tackle Widevine via MediaSource capture for Netflix as its own sub-phase if time permits — it's significantly more work than CF.

2. For Widevine specifically, does the site even allow non-EME playback? Some Netflix builds require CDM; others allow key delivery over HTTP. Inspect network traffic.

**Likely fixes**:
- Remove `throw new Error("SAMPLE-AES/DRM streams can't be saved")` at fetcher.ts:52 and :75, replace with a path that decrypts SAMPLE-AES (via ffmpeg-wasm or native ffmpeg in background service worker).
- For Widevine: build a second ingest pipeline using `MediaSource` + `EncryptedMediaExtension` where we attach the video element's MediaKeys to an offscreen canvas capture or WebCodecs reader.

**Acceptance test**: 
- SAMPLE-AES HLS (find a public test stream) downloads and plays offline.
- Netflix episode (Phase 2b, if scope allows): downloads and plays offline with audio + subs.

---

### Phase 3 — Live Streams 🟢 LATER
Currently refused outright (`if (pl.live)`). User hasn't explicitly asked for live recording; this is lower priority than CF/DRM. Note in case it becomes a blocker: could either buffer as-is until the playlist ends, or drop support entirely with a friendly "live streams not saved" message instead of an error.

### Phase 1 research notes (why CF blocks in-page fetches)

Hypotheses under investigation:
- **Cross-subdomain segments**: video likely served from different subdomain/CDN than page origin → cf_clearance cookie may not apply there, or headers look different for cross-origin vs same-origin requests  
- **Header fingerprinting differences**: missing/mismatched Referer compared to browser's native media player requests; Sec-Fetch-* context differs between script-initiated fetch() and actual video element consumption
- **Rate limiting on media paths**: many quick sequential requests trigger limits unlike normal viewing patterns

**Current implementation plan for diagnostics + potential fix:**
1. Add explicit `Referer` header set to full page URL (preserving search params) on both text & byte fetches  
2. Detect Cloudflare challenge responses specifically (HTML containing "Just a moment..." or similar markers, non-media content-type when expecting binary) and log diagnostic info: exact status code, whether it's an HTML error vs clean failure, domain of failing URL
3. Report exact failures back through existing error path so we learn exactly which requests fail first (playlist? init segment? subsequent segments?)

**Success criteria for Phase 1:** SaveOffline on the target episode completes without Cloudflare errors in logs; if it still fails, logs must clearly show status code + domain so next iteration can precisely target what's missing.
- User wants **no more intentional limitations** — override PRODUCTION_PLAN.md's "DRM is later-phase optional" stance. We're doing the full bypass now.
- If Phase 1 turns out to be site-specific rate-limiting rather than CF, still fix it in content/ingest/index.ts so the fetch path is reusable across any CF-fronted site later.

## Findings 2026-12-16 (real-browser runs in Brave, reanime.cz → fetch8.flixcloud.cc)
- fetch8.flixcloud.cc answers CORS for any origin but not with cookies: `credentials: "include"` → "Failed to fetch". Fixed: in-page fetch retries without cookies and remembers the host.
- Its media playlists have no `#EXT-X-ENDLIST`; the live check now also accepts PLAYLIST-TYPE:VOD or an unchanged playlist on a second fetch.
- The variant playlist lists ONE entry: a long opaque token path (base64-like, with `+` and `/`), not a media segment. Requesting it returns HTTP 403 (with the player's default referrer too). The site's player evidently turns those entries into the real URLs with its own code. The engine path's ffmpeg "Invalid data" fits the same playlist.
- Diagnostics kept: a no-response error appends what the network saw (status, allow-origin, net error) via the background's `net.why`.

## Proof 2026-12-16: capture-on-play via an MSE hook works on reanime.cz
Approach (what CocoCut-style tools do): a MAIN-world script in every frame at document_start wraps `MediaSource.prototype.addSourceBuffer` and `SourceBuffer.prototype.appendBuffer` and copies each appended chunk. The player has already done the Cloudflare-session fetch and resolved the opaque playlist tokens, so we never fetch segments ourselves.
- Test: Playwright driving /usr/bin/chromium, hook via addInitScript (same timing/world as our `main-world.content.ts`), Mashle ep 1 (flixcloud.cc/e/mgmtzn9gz9iu inside reanime's iframe), muted, playbackRate 16.
- Player: blob: src, 2 SourceBuffers `video/mp4;codecs=avc1.640028` (1920×1080) + `audio/mp4;codecs=mp4a.40.2`; fMP4 (one ftyp+moov, then moof+mdat). No EME. It starts 3 blob workers (probably the token → segment resolver) but appends on the main thread, so the page hook sees everything.
- Full episode: 237 video + 238 audio fragments, 481 MB + 52 MB, captured in ~2 min of wall time. Fragments sorted by `tfdt`, muxed with `ffmpeg -c copy` → 1422 s MKV that decodes end to end; frames at 0:05, 11:40, 23:20 are correct.
- The embed URL can't be opened on its own (404 unless framed by reanime.cz), so this has to run inside the iframe (`allFrames` + `matchAboutBlank` are already set).
- Must-haves for the real version: (1) stream chunks out of the page as they arrive (the site's auto-next replaced the iframe at the end of one run and every byte still in the page was lost; it also avoids ~500 MB of page memory); (2) reorder/dedupe fragments by `tfdt` (the site resumes at the last watched position, so early fragments arrive after later ones); (3) check coverage against `duration` before saying done (a user seek leaves gaps; offer to re-run from the gap); (4) switch off the site's Auto Next during a capture, or detect the frame unloading.
- Limits: playback-speed bound (~12× here); MSE used from a worker would bypass a page hook; under EME the captured bytes are still encrypted, so this does not solve Phase 2 (Widevine).
- Proof scripts: docs/poc/mse-capture/ (hook.js, run.mjs, reassemble.py; `npm i playwright-core` to run).

## Built 2026-12-16: "From the player" (Save Offline)
- Code: `apps/extension/src/download/capture.ts` (MAIN-world recorder + seek planner), `main-world/installers/mse.ts`, `content/capture/index.ts` (drives the player, streams chunks), background `streams` plugin (`capture.hello` / `capture.available` / `download.capture`, reloads the player frame with the recorder armed), `SaveOffline.tsx` button; engine `app/media/fmp4.py` + `ingest.begin(capture=True)` (chunks in arrival order; reordered by tfdt, repeats/overlaps dropped, gaps logged; a mid-capture quality change is re-encoded to the best size).
- End-to-end (real engine + built extension in Chromium, `docs/poc/mse-capture/e2e.mjs`): Mashle ep 1 → 1920×1080 H.264 + AAC MP4, 23:42, 532 MB, decodes cleanly. Button to saved file: 96 s (~15× real time).
- Update (same day): it runs from the **In-browser** button (pages with a MediaSource player; others still fetch segments). Interrupted captures **resume** (engine matches page + stream key, returns the times it has; the frame skips them). The page's subtitle list (inline `{url, language}` data; reanime/flixcloud lists ~20 ASS/SRT tracks on fernbucket.cc) is saved beside the video for the study languages + help language (English by default). hls.js players are held at their best quality. A finished capture removes the page's stalled in-page segment downloads.
- Brave end-to-end (`docs/poc/mse-capture/e2e-resume.mjs`, browser config isolated so it can't reach the installed native host): leave the page at 22% → back → continues from 5:18 → 1422 s MP4, identical in size to an uninterrupted capture, + en.srt, vi.srt, de.ass, ru.ass. 146 s including the interruption.
- Still open: tab should stay visible (hidden tabs untested); MSE-in-worker and WebM players refused with a message; PGS (image) subtitles skipped; DRM refused.

## 2026-12-16: tsukuyomi.tv slow / paused, YouTube "format not available"
- tsukuyomi.tv's player (hls.js in worker.tsukuyomi.tv) gets every playlist and segment through the site's proxy
  `/api/miruro-hls?ref=<referer>&url=<host URL>`: ~8 KB/s (85 s for a 668 KB segment the host sends in 0.5 s), so
  the capture ran at ~0.46× real time and stalled (60 s limit), and the player's mirror fallback restarted it.
  Hosts need only `Referer: <ref>` (403 without) and refuse Python's TLS (WRONG_VERSION_NUMBER): yt-dlp with
  impersonation works. Now: the engine unwraps such proxy URLs and fetches from the host first (full 25:42 1080p
  episode in 76 s); In-browser hands proxied streams to the engine; capture stall limit 3 min, any arriving chunk counts.
- YouTube: the panel's "720" went to yt-dlp as a format id (no such format) and "best" meant the best single file
  (360p). `format_for()` maps them to height-capped selectors.
- The weekly yt-dlp self-update swapped files under a running download ("No module named yt_dlp.extractor.generic");
  downloads and the update now share a lock (`app/media/ytdlp_lock.py`). `uv run` also re-syncs yt-dlp to the lock.

## 2026-12-16: skipping to flixcloud's final links (reanime): viable
- flixcloud playlists (`/_v8/…` player v=2, `/_v7/…` v=1) are served obfuscated (base64 cipher, same prefix for
  every playlist) and decoded by the player's script. Not reverse-engineered on purpose.
- Once the player has run, hls.js (window.Hls 1.6.7, already hooked for the quality lock) holds the decoded lists:
  1080p + 480p video (237 pieces, 1422 s), audio "Native" (jpn) and "English" (dub), pieces on fernbucket.cc /
  lostdreamland.cc with fake image names. Each piece: standard HLS AES-128, one `key.bin` on fetchN.flixcloud.cc,
  IV = sequence number; decrypted = MPEG-TS behind a 188-byte fake image header (strip_prefix handles it).
- Outside the page: pieces and key need only `Referer: https://flixcloud.cc/` (404 / no key without; no cookies, no
  Cloudflare challenge, plain curl works). 40 pieces (113 MB) in 12 s with 8 parallel = 9.3 MB/s, so a 1080p episode
  (~530 MB) in about a minute, in the background, without playing it, and the dub audio is reachable too.
- Plan if built: the MAIN-world hook reads the active hls.js level/audio fragment lists (url, duration, key URI, IV)
  after the player loaded them, the extension writes a plain m3u8 for the engine, and the engine downloads it with
  the referrer (ffmpeg/yt-dlp handle AES-128). Capture stays the fallback. Probe: docs/poc/mse-capture/flix-final-links.mjs
- Built (same day), in the page rather than the engine: In-browser on a page with a MediaSource player first asks the
  MAIN-world hook for the player's lists (`download/playerlists.ts`: best level + selected audio from hls.js, written
  out as plain VOD m3u8 with key URI and explicit IV), and the frame's existing segment downloader (`runIngest`,
  8 parallel) fetches, decrypts and uploads them, plus the page's subtitle files as whole files (engine: tracks with
  `format` vtt/srt/ass, one segment, copied as is). The engine marks these saves `player`; a stopped one continues
  when the player's frame comes back (never from the scrambled stream URL). No hls.js (or the run fails) → capture.
- End-to-end on reanime (`docs/poc/mse-capture/e2e-lists.mjs`, isolated engine): Mashle ep 2 → 1920×1080 H.264 + AAC,
  1422 s, 535 MB, + en.srt, vi.srt, de.ass, ru.ass. Left at 2%, came back, finished by itself. Uninterrupted: 166 s,
  ~3.2 MB/s (the upload to the engine through the extension is now the limit, not the hosts).
- Still open: the English dub isn't offered (the selected audio track is saved); a click before the player has
  started still takes the old stream-URL path.

## 2026-12-16: From FlixCloud skips straight to the file
- The button used to open flixcloud.cc/d/<code> in a popup (third-party scripts blocked), press "Get Download
  Link", wait out its ~10 s countdown, press "Download File", take over the browser download and move it into the
  library. Now, for FlixCloud only, it hands the link to the engine (`POST /downloads`, strategy captured,
  streamUrl = the /d/ page, title = the tab's title) and `app/media/hosts.py` resolves it: `/d/<code>/__data.json`
  (SvelteKit page data, no Cloudflare check) → `fetchN.flixcloud.cc/download/<fileId>?token=…` → 302 to
  `dl.spacedl.top/dl/…mkv?exp&sig`. Token tied to the client IP, ~6 h; file link ~15 min; ranges accepted. A plain
  single connection runs at the line's speed (7.8 MB/s here; 8 connections 8.7 MB/s), so yt-dlp downloads it as is.
  Other hosts keep the page-and-buttons path. Note: this skips the host's countdown/ad page (the user's decision).
- End-to-end (`docs/poc/mse-capture/e2e-hostfile.mjs`, isolated engine): Mashle ep 2 → the uploader's original MKV,
  1920×1080 H.264, Japanese + English (dub) audio, 19 embedded subtitle tracks, 23:42, 662 MB, in 86 s from the click.

## 2026-12-16: Download tries every way; subtitles checked
- Panel: Download = chain (host's original file → engine download → site/host download button → in-page save),
  In-browser = the in-page save alone; the separate "From <host>" button is gone (it's a step of Download). Each
  failure moves on; all failing lists each way's reason. Runs in a per-tab controller (`SaveController`): the panel
  re-rendered on a session change mid-save and lost a save that had worked. Download requests carry the tab's title.
- Subtitles via the FlixCloud original file: 19 embedded tracks; the app keeps the 7 in languages it supports
  (en ×4, de, ru, vi). No Japanese subtitles in that upload.
- amasian.tv (OnDemandKorea platform): plain HLS `hls-mh.ondemandkorea.com/…/master_1080p-….m3u8`, no DRM, one
  English WebVTT subtitle playlist (1,375 pieces); the engine (yt-dlp, 8 at once) gets all 1,179 cues in ~9 s.
  yt-dlp doesn't know the page itself; the captured stream works.
- amasian.tv end-to-end (real panel, isolated engine): the first Download failed because the subtitle pieces,
  labelled as HLS, pushed the master out of the 30 remembered streams and a piece went to the engine. Now URLs
  ending in subtitle/segment/key/image extensions are never streams (`notAStream`). Then: Download → direct
  download, whole film (2:17:30 at 360p, 1.1 GB) + `.en.vtt` in 134 s. In-browser: the player isn't a global hls.js,
  so it fetches the stream's segments (10% of the 1080p film in 2 min); the in-page order is now player's lists →
  segments → capture (a segment save refused from its first piece moves on to capture).
- File names drop a leading "Watch"/"Stream" and a trailing " - <the page's own site>".
- reanime end-to-end (real panel): Download → the host's original file, saved, shown as such after the panel redrew.
- Page subtitles (2026-12-16, animevillage.org): the page's API lists 32 tracks, handed to the player as `<track>`
  elements through its proxy (`…/subtitles?url=<mysubsplay>&referer=https://megaplay.buzz/`); the stream has none.
  The extension now sends the page's list with every save; the engine keeps 8 (ja, en, zh ×2, de, ko, ru, vi) and
  fetched all 8 (direct with the page as referrer: 403; through the proxy's real address and referrer: OK). The full
  panel save didn't finish in the test: the video host answered the Japanese audio with 429 (rate limit).
- reanime: "The Detective Is Already Dead S2 E11" got two "English" tracks that were the player's seek-bar previews
  (`thumbnails/sprite_0.webp#xywh=…`); the parser now refuses such tracks.
