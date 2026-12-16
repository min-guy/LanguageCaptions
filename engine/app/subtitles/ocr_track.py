"""6G: build an `ocr` track from sampled video frames of burned-in subtitles.

Frames (cropped to the subtitle band by the extension) arrive ~1/s with their wall-clock time; text that stays
the same across frames extends the current cue, a change closes it. Cues go to panels live
(`session.cueUpdate`) and are stored as an `ocr` track (normally the help-language translation, aligned by
time to the Whisper/target track).
"""

from __future__ import annotations

import difflib
import json
import logging
import threading
from typing import Any

from app.hub import audio_in
from app.subtitles import ocr_region

log = logging.getLogger(__name__)


def same_text(a: str, b: str) -> bool:
    """Whether two OCR readings are the same line (tolerates OCR noise)."""
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


class OcrTrack:
    """Builds cues from OCR'd frames of one session."""
    def __init__(self, engine: Any, session: Any, lang: str | None) -> None:
        self.engine, self.session, self.lang = engine, session, lang
        self.track_id = f"ocr-{session.id}"
        self.cues: list[dict[str, Any]] = []
        self.cur: dict[str, Any] | None = None
        self.lock = threading.Lock()
        self.region = ocr_region.RegionFinder()

    def add_frame(self, media_ms: float, lines: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Feed one frame's OCR lines; returns a finished cue when the text changed."""
        text = "\n".join(line["text"].strip() for line in lines).strip()
        with self.lock:
            done = None
            if self.cur and (not text or not same_text(self.cur["text"], text)):
                done = self._close(media_ms)
            if text and self.cur is None:
                self.cur = {"startMs": round(media_ms), "endMs": round(media_ms) + 500, "text": text,
                            "reads": {text: 1}}
            elif text and self.cur is not None:
                self.cur["endMs"] = round(media_ms) + 500
                reads = self.cur["reads"]
                reads[text] = reads.get(text, 0) + 1
                # the reading seen in most frames wins (one bad frame doesn't decide), ties: the longer one
                self.cur["text"] = max(reads, key=lambda t: (reads[t], len(t)))
            return done

    def _close(self, at_ms: float) -> dict[str, Any] | None:
        c = self.cur
        self.cur = None
        if c is None:
            return None
        c["endMs"] = max(c["startMs"] + 300, min(c["endMs"], round(at_ms)))
        c.pop("reads", None)
        c["id"] = f"{self.track_id}-{len(self.cues)}"
        self.cues.append(c)
        self.engine.hub.publish({"type": "session.cueUpdate", "payload": {
            "sessionId": self.session.id, "trackId": self.track_id, "cues": [c], "live": True}},
            session_id=self.session.id)
        return c

    def save(self) -> None:
        with self.lock:
            if self.cur:
                self._close(self.cur["endMs"])
            cues = list(self.cues)
        if not cues:
            return
        from app.subtitles.sessions import ingest_and_store, refresh_sessions

        events = [{"tStartMs": c["startMs"], "dDurationMs": c["endMs"] - c["startMs"],
                   "segs": [{"utf8": c["text"]}]} for c in cues]
        ingest_and_store(self.engine, self.session.media.mediaId,
                         {"format": "json3", "lang": self.lang, "kind": "ocr", "label": "OCR (burned-in)",
                          "body": json.dumps({"events": events}, ensure_ascii=False)}, self.track_id)
        refresh_sessions(self.engine, self.session.media.mediaId)


_tracks: dict[str, OcrTrack] = {}


def track_for(engine: Any, session: Any, lang: str | None) -> OcrTrack:
    """The OCR track of a session (created on first frame)."""
    t = _tracks.get(session.id)
    if t is None:
        t = _tracks[session.id] = OcrTrack(engine, session, lang)
    return t


def frame(engine: Any, session: Any, image: bytes, wall_ms: float | None, media_ms: float | None,
          lang: str | None) -> dict[str, Any]:
    """OCR one frame and feed it to the session's OCR track."""
    from app.ai import runtime

    if media_ms is None and wall_ms is not None:
        media_ms = audio_in.stream(session.id).media_at(wall_ms)
    if media_ms is None:
        return {"skipped": "no playback position for this frame"}
    _fetch_recognizer(engine, lang)
    track = track_for(engine, session, lang)
    finder = track.region
    if finder.region is not None:
        lines = runtime.ocr(ocr_region.crop_band(image, finder.region), lang)
        finder.band_result(bool(lines))
    else:  # still looking for the subtitles: read the whole frame
        width, height = ocr_region.size_of(image)
        whole = runtime.ocr(image, lang)
        finder.feed(whole, width, height)
        lines = finder.in_default_band(whole, height)
    done = track.add_frame(media_ms, lines)
    out: dict[str, Any] = {"text": "\n".join(x["text"] for x in lines), "closed": done}
    if finder.region is not None:
        out["region"] = {"y": round(finder.region[0], 4), "h": round(finder.region[1] - finder.region[0], 4)}
    return out


_asked: set[str] = set()


def _fetch_recognizer(engine: Any, lang: str | None) -> None:
    """Download the language's text recognizer (about 10 MB) the first time OCR runs for it; until it is
    installed the bundled Chinese/English one is used. Not in Offline mode."""
    from app.ai import runtime
    from app.ai.state import offline_mode

    model_id = runtime.missing_ocr_model(lang)
    if not model_id or model_id in _asked or offline_mode():
        return
    _asked.add(model_id)
    try:
        from app.ai.downloads import enqueue_download

        enqueue_download(model_id, engine)
    except Exception:
        _asked.discard(model_id)
        log.info("could not queue the OCR model %s", model_id, exc_info=True)


def stop(session_id: str) -> int:
    """Stop OCR for a session and save its track; returns the cue count."""
    t = _tracks.pop(session_id, None)
    if t is None:
        return 0
    t.save()
    return len(t.cues)
