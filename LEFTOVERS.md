# Leftover tasks

What is still open after Phases 0–8 on branch `iteration`. Everything else in `PRODUCTION_PLAN.md` has been built.

## Not built

| Item | What's missing |
|---|---|
| 8B LAN compute node | Engine `--worker` mode, sending ASR/MT/LLM jobs over the LAN with token auth, "remote" models in the registry. |
| 8C Windows build | WASAPI notes, Windows paths, NSIS installer, CUDA on Windows. Needs a Windows machine. |
| 8D More backends | vLLM/ExLlamaV2, ROCm, Apple Metal. Needs other hardware. |
| 8F Pitch accent (ja) | Needs a pitch-accent data source (e.g. Kanjium) added to the dictionary pipeline. |
| 8F Grammar-pattern tracking | Not started. |
| 8A DRM site adapters | Viki/Netflix-specific adapters. The generic part (thumbnail instead of a screenshot, download disabled) is done. |
| 6G subtitle-region auto-detect | OCR and the blur mask use a fixed bottom band of the video. |
| 6J separate audio renditions | Strategy 3 (in-browser download) saves only streams whose audio is in the video segments. Live streams and SAMPLE-AES are refused. |
| 6D fingerprint confirmation | Mirror sites are matched by title/episode only, not confirmed by audio fingerprint. |
| Whisper re-transcribe job | "Re-transcribe the whole episode later" (after live subtitles) is not queued automatically. |
| Desktop setup wizard | The known-word seeding step lives in Settings → Languages, not in the first-run wizard. |

## Built but not verified on real sites or hardware

- **Browser extension in Brave:** nothing has been tried on live sites (YouTube, Bilibili, ARD/ZDF, niconico, Rutube, unofficial embed hosts). These are the Phase 5/6 exit checks.
- **Bilibili and Rutube subtitle APIs:** the endpoints are best guesses and may need adjusting.
- **Local LLM** (Explain/Ask, AI definitions): needs `llama-server` installed and a GGUF model downloaded from Settings → Models.
- **Dictionary rebuild:** Russian stress and Hán-Việt readings only appear after rebuilding `dict.db` from the full Wiktionary dumps.
- **Test fixtures:** `fixtures/sites/` holds 3 hand-written bundles. Replace them with bundles recorded on real sites (panel → Developer → Test corpus mode).
- **6J exit check:** 5 unofficial sites downloading complete, playable episodes.
