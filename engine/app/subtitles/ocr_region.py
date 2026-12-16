"""6G: find where a video's burned-in subtitles are.

The extension sends whole video frames. Until the region is known, every frame is read whole and its text rows
are collected; subtitles are the rows near the horizontal centre that keep changing at about the same height
(a channel logo or a sign keeps its text, so it never wins). Once found, frames are cut to that band before
reading (faster, and no on-screen signs in the cues), and the band is reported so the blur mask can cover it.
If the band stays empty for a long time (another video, subtitles moved) the search starts again.
"""

from __future__ import annotations

import io
from typing import Any

# before the band is known, rows in the bottom part of the frame count as subtitles (the usual place)
DEFAULT_BAND = (0.4, 1.0)
MIN_TEXTS = 3  # different subtitle texts seen at one height before the band is trusted
GIVE_UP_FRAMES = 40  # frames read whole without a clear band: take the best guess (needs 2 texts)
RESET_AFTER = 180  # frames (about 3 minutes) with nothing in the band: look again


def _span(line: dict[str, Any]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in line["box"]]
    ys = [p[1] for p in line["box"]]
    return min(xs), max(xs), min(ys), max(ys)


class RegionFinder:
    """Learns the subtitle band of one session's frames (fractions of the frame height)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.rows: list[tuple[float, float, float, str]] = []  # (centre y, top, bottom, text), as fractions
        self.frames = 0
        self.region: tuple[float, float] | None = None
        self.empty = 0

    def feed(self, lines: list[dict[str, Any]], width: int, height: int) -> None:
        """A whole frame's rows (pixel boxes), while the band is not known yet."""
        self.frames += 1
        for line in lines:
            x0, x1, y0, y1 = _span(line)
            cx = (x0 + x1) / 2 / width
            if abs(cx - 0.5) > 0.2 or (x1 - x0) / width < 0.03:
                continue  # subtitles are centred
            self.rows.append(((y0 + y1) / 2 / height, y0 / height, y1 / height, line["text"].strip()))
        self.region = self._decide()

    def _decide(self) -> tuple[float, float] | None:
        clusters: list[list[tuple[float, float, float, str]]] = []
        for r in sorted(self.rows):
            if clusters and r[0] - clusters[-1][-1][0] <= 0.06:
                clusters[-1].append(r)
            else:
                clusters.append([r])
        if not clusters:
            return None

        def texts(c: list[tuple[float, float, float, str]]) -> int:
            return len({r[3] for r in c})

        # most different texts wins; a tie goes to the lower band (where subtitles usually are)
        best = max(clusters, key=lambda c: (texts(c), sum(r[0] for r in c) / len(c)))
        need = MIN_TEXTS if self.frames < GIVE_UP_FRAMES else 2
        if texts(best) < need:
            return None
        top, bottom = min(r[1] for r in best), max(r[2] for r in best)
        line = sorted(r[2] - r[1] for r in best)[len(best) // 2]
        # room for a second line: subtitles at the bottom grow upwards, at the top downwards
        if (top + bottom) / 2 > 0.5:
            top -= line * 1.3
        else:
            bottom += line * 1.3
        return max(0.0, top - line * 0.4), min(1.0, bottom + line * 0.4)

    def in_default_band(self, lines: list[dict[str, Any]], height: int) -> list[dict[str, Any]]:
        """While searching: the rows that would have been read from the usual bottom band."""
        lo, hi = DEFAULT_BAND
        return [x for x in lines if lo <= (_span(x)[2] + _span(x)[3]) / 2 / height <= hi]

    def band_result(self, had_text: bool) -> None:
        """After a frame read inside the band: start over after a long empty stretch."""
        self.empty = 0 if had_text else self.empty + 1
        if self.empty >= RESET_AFTER:
            self.reset()


def size_of(image: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(image)) as img:
        return img.size


def crop_band(image: bytes, region: tuple[float, float]) -> bytes:
    """The band of the frame, as PNG."""
    from PIL import Image

    with Image.open(io.BytesIO(image)) as img:
        w, h = img.size
        band = img.convert("RGB").crop((0, int(region[0] * h), w, max(int(region[0] * h) + 1, int(region[1] * h))))
        out = io.BytesIO()
        band.save(out, "PNG")
        return out.getvalue()
