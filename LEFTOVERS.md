# Leftover tasks

What is still open after Phases 0–8 on branch `iteration` (updated December 2026: the Windows installer and Linux
AppImage are built in CI, the wizard has the known-words step, live subtitles queue a whole-episode transcription,
and local LLMs run through `llama-server`). Everything else in `PRODUCTION_PLAN.md` has been built.

## Not built

| Item | What's missing |
|---|---|
| 8D More backends | vLLM/ExLlamaV2, ROCm, Apple Metal. Needs other hardware. |
| 8A DRM site adapters | Viki/Netflix-specific adapters. The generic part (thumbnail instead of a screenshot, download disabled) is done. |

Live streams and SAMPLE-AES (DRM) streams are refused by the in-browser download on purpose.

## Built but not verified on real sites or hardware

- **Browser extension in Brave:** nothing has been tried on live sites (YouTube, Bilibili, ARD/ZDF, niconico, Rutube, unofficial embed hosts). These are the Phase 5/6 exit checks.
- **Bilibili and Rutube subtitle APIs:** the endpoints are best guesses and may need adjusting.
- **Dictionary rebuild:** Russian stress and Hán-Việt readings only appear after rebuilding `dict.db` from the full Wiktionary dumps.
- **Test fixtures:** `fixtures/sites/` holds 3 hand-written bundles. Replace them with bundles recorded on real sites (panel → Developer → Test corpus mode).
- **6J exit check:** 5 unofficial sites downloading complete, playable episodes.
- **Home network (8B):** tested with two engines on one computer (loopback standing in for the network), not yet
  across two computers; broadcast discovery depends on the router passing broadcasts.
- **Audio fingerprints (6D):** tested on generated audio; thresholds (same ≥0.85 with a 0.15 peak, different <0.75 or
  <0.08 peak) may need tuning on real mirrors.
- **Subtitle band (6G):** tested on generated frames, not on live sites.
- **Watch in context on a site:** jumping to the moment relies on the extension finding the page's video.

## Ideas noted while working

- **OCR speed:** about 1 s per frame on the CPU (VietOCR 1.5 s); running the recognizers on the GPU would allow
  more frames per second.
- **Whisper large-v3 for Translate ahead** is used when installed but was not downloaded or timed on the 4 GB laptop.

- **Names in machine translation:** both local models mangle character names and titles (Hy-MT2 more than Qwen).
  A per-show glossary (names kept from earlier episodes, or typed by the user) passed in the translation prompt would
  fix most of it.
- **Page titles of streamed videos** keep the site's wording ("Watch Joy of Life Online | E01 | OnDemandKorea");
  site adapters could clean them.
