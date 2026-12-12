"""Dual-track alignment by time overlap, and per-media offset."""

from __future__ import annotations

from app.contracts import Cue, WordTiming


def apply_offset(cues: list[Cue], offset_ms: int) -> list[Cue]:
    """Shift all cues (and word timings) by ``offset_ms`` (positive = later), clamped at 0."""
    def sh(v: int) -> int:
        return max(0, v + offset_ms)

    out = []
    for c in cues:
        words = (
            [WordTiming(startMs=sh(w.startMs), endMs=sh(w.endMs), i=w.i) for w in c.words]
            if c.words
            else None
        )
        out.append(c.model_copy(update={"startMs": sh(c.startMs), "endMs": sh(c.endMs),
                                        "words": words}))
    return out


def _overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return min(a1, b1) - max(a0, b0)


def align_translation(
    target: list[Cue], translation: list[Cue], *, min_ratio: float = 0.2, tolerance_ms: int = 300
) -> list[Cue]:
    """Attach translation-track text to target cues by time overlap.

    Each translation cue is assigned to the single target cue it overlaps most (zero-length cues
    are matched by containment, within ``tolerance_ms``); several translation cues landing on one
    target are joined with newlines in time order. Returns new target cues.
    """
    order = sorted(range(len(target)), key=lambda k: (target[k].startMs, target[k].endMs))
    starts = [target[k].startMs for k in order]
    max_len = max((c.endMs - c.startMs for c in target), default=0)
    from bisect import bisect_left, bisect_right

    assigned: dict[int, list[Cue]] = {}
    for t in sorted(translation, key=lambda c: (c.startMs, c.endMs)):
        if not t.text.strip():
            continue
        lo = bisect_left(starts, t.startMs - max_len - tolerance_ms)
        hi = bisect_right(starts, t.endMs + tolerance_ms)
        dur = max(t.endMs - t.startMs, 1)
        best: tuple[float, int] | None = None
        for pos in range(lo, hi):
            k = order[pos]
            c = target[k]
            ov = _overlap(c.startMs, c.endMs, t.startMs, t.endMs)
            if t.endMs <= t.startMs:  # point cue: containment with tolerance
                ov = 1 if c.startMs - tolerance_ms <= t.startMs <= c.endMs + tolerance_ms else 0
                score = float(ov)
            else:
                score = ov / dur
                if ov / max(c.endMs - c.startMs, 1) >= 0.5:
                    score = max(score, min_ratio)  # target mostly covered by translation cue
            if ov > 0 and score >= min_ratio and (best is None or ov > best[0]):
                best = (float(ov), k)
        if best is not None:
            assigned.setdefault(best[1], []).append(t)
    out = list(target)
    for k, ts in assigned.items():
        text = "\n".join(t.text for t in ts)
        out[k] = target[k].model_copy(update={"translation": text})
    return out
