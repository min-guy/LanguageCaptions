"""PipelineStage protocol, discovery (stages/<nn>_<stage>.py) and runner."""

from __future__ import annotations

import importlib
import pkgutil
import re
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from app.contracts import SubtitleTrack

_STAGE_RE = re.compile(r"^(\d+)_[a-z0-9_]+$")


@dataclass
class StageContext:
    """Data passed through the subtitle pipeline stages."""
    help_lang: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    trace: list[str] = field(default_factory=list)


@runtime_checkable
class PipelineStage(Protocol):
    """One step of the subtitle pipeline (parse, clean, detect, tokenize…)."""
    name: str

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack: ...



class EchoStage:
    """Returns the track unchanged and records its name in ctx.trace."""

    name = "echo"

    def run(self, track: SubtitleTrack, ctx: StageContext) -> SubtitleTrack:
        ctx.trace.append(self.name)
        return track


def discover_stages() -> list[tuple[int, str, PipelineStage]]:
    """Load app/subtitles/stages/NN_name.py in order."""
    from app.subtitles import stages as stages_pkg

    found: list[tuple[int, str, PipelineStage]] = []
    for info in pkgutil.iter_modules(stages_pkg.__path__):
        m = _STAGE_RE.match(info.name)
        if not m:
            continue
        mod = importlib.import_module(f"{stages_pkg.__name__}.{info.name}")
        stage = getattr(mod, "STAGE", None)
        if stage is not None and isinstance(stage, PipelineStage):
            found.append((int(m.group(1)), info.name, stage))
    found.sort(key=lambda t: (t[0], t[1]))
    return found


def run_pipeline(
    track: SubtitleTrack, ctx: StageContext, stages: list[PipelineStage] | None = None
) -> SubtitleTrack:
    """Run all stages over a raw track."""
    if stages is None:
        stages = [s for _, _, s in discover_stages()]
    for stage in stages:
        track = stage.run(track, ctx)
    return track
