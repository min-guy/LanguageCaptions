# Leftover tasks

What is still open after Phases 0–8 on branch `iteration` (updated December 2026: the Windows installer and Linux
AppImage are built in CI, the wizard has the known-words step, live subtitles queue a whole-episode transcription,
and local LLMs run through `llama-server`). Everything else in `PRODUCTION_PLAN.md` has been built.

## Not built

| Item | What's missing |
|---|---|
| 8B LAN compute node | Engine `--worker` mode, sending ASR/MT/LLM jobs over the LAN with token auth, "remote" models in the registry. |
| 8D More backends | vLLM/ExLlamaV2, ROCm, Apple Metal. Needs other hardware. |
| 8F Grammar-pattern tracking | Not started. |
| 8A DRM site adapters | Viki/Netflix-specific adapters. The generic part (thumbnail instead of a screenshot, download disabled) is done. |
| 6G subtitle-region auto-detect | OCR and the blur mask use a fixed bottom band of the video. |
| 6J separate audio renditions | Strategy 3 (in-browser download) saves only streams whose audio is in the video segments. Live streams and SAMPLE-AES are refused. |
| 6D fingerprint confirmation | Mirror sites are matched by title/episode only, not confirmed by audio fingerprint. |

## Built but not verified on real sites or hardware

- **Browser extension in Brave:** nothing has been tried on live sites (YouTube, Bilibili, ARD/ZDF, niconico, Rutube, unofficial embed hosts). These are the Phase 5/6 exit checks.
- **Bilibili and Rutube subtitle APIs:** the endpoints are best guesses and may need adjusting.
- **Dictionary rebuild:** Russian stress and Hán-Việt readings only appear after rebuilding `dict.db` from the full Wiktionary dumps.
- **Test fixtures:** `fixtures/sites/` holds 3 hand-written bundles. Replace them with bundles recorded on real sites (panel → Developer → Test corpus mode).
- **6J exit check:** 5 unofficial sites downloading complete, playable episodes.

## Ideas noted while working

- **Vietnamese OCR** reads the letters but drops most tone marks (the PP-OCRv5 Latin recognizer has no Vietnamese
  characters); a Vietnamese recognizer (e.g. a VietOCR model exported to ONNX) would fix it.
- **Whisper large-v3 for Translate ahead** is used when installed but was not downloaded or timed on the 4 GB laptop.
- **Duplicate subtitle tracks:** the same OnDemandKorea episode had six identical Korean tracks saved (one per visit);
  saving could skip a track whose cues match an existing one.
- **Names in machine translation:** both local models mangle character names and titles (Hy-MT2 more than Qwen).
  A per-show glossary (names kept from earlier episodes, or typed by the user) passed in the translation prompt would
  fix most of it.
- **Page titles of streamed videos** keep the site's wording ("Watch Joy of Life Online | E01 | OnDemandKorea");
  site adapters could clean them.
