"""SubtitleService facade: raw upload -> processed SubtitleTrack (used by 2A / 3G)."""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
from numpy.typing import NDArray

from app.contracts import AutosyncResponse, Cue, SubtitleTrack, UploadTrackRequest
from app.subtitles import autosync as _autosync
from app.subtitles.align import align_translation, apply_offset
from app.subtitles.stage import PipelineStage, StageContext, run_pipeline


class SubtitleService:
    """Stateless facade over the pipeline (stages 10-60), alignment, offset and auto-sync."""

    def __init__(self, stages: list[PipelineStage] | None = None) -> None:
        self._stages = stages

    def ingest(
        self,
        upload: UploadTrackRequest | dict[str, Any],
        *,
        track_id: str | None = None,
        help_lang: str | None = None,
        ctx: StageContext | None = None,
    ) -> SubtitleTrack:
        """Parse, clean, detect language and tokenize an upload ``{format, lang?, kind, body}``.

        Raises ``SubtitleError`` (a ValueError) for oversized / unparsable input.
        """
        req = upload if isinstance(upload, UploadTrackRequest) else UploadTrackRequest(**upload)
        ctx = ctx or StageContext(help_lang=help_lang)
        ctx.data["raw"] = {"format": req.format, "body": req.body}
        track = SubtitleTrack(
            id=track_id or f"trk-{uuid.uuid4().hex[:12]}",
            lang=req.lang or "und",
            kind=req.kind,
            label=req.label,
            cues=[],
        )
        out = run_pipeline(track, ctx, self._stages)
        cues = [c.model_copy(update={"id": f"{out.id}-{c.id}"}) for c in out.cues or []]
        return out.model_copy(update={"cues": cues})

    @staticmethod
    def align_translation(target: SubtitleTrack, translation: SubtitleTrack) -> SubtitleTrack:
        """Fill ``cue.translation`` of the target track from the translation track by overlap."""
        cues = align_translation(target.cues or [], translation.cues or [])
        return target.model_copy(update={"cues": cues})

    @staticmethod
    def apply_offset(track: SubtitleTrack, offset_ms: int) -> SubtitleTrack:
        return track.model_copy(update={"cues": apply_offset(track.cues or [], offset_ms)})

    @staticmethod
    def autosync(
        track: SubtitleTrack,
        pcm: NDArray[np.generic],
        sample_rate: int,
        method: str = "captured_audio",
    ) -> AutosyncResponse:
        cues: list[Cue] = track.cues or []
        return _autosync.autosync(track.id, cues, pcm, sample_rate, method)
