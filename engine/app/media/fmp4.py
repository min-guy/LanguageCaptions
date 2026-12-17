"""Fragmented MP4 (fMP4) reassembly for videos captured from a page's player (MSE capture).

A captured track is a series of chunks in the order the player appended them: an init segment (ftyp+moov) and
moof+mdat fragments. Seeks and resumed playback make fragments arrive out of order or twice, and a player that
changes quality appends a new init segment. `join_fragments` puts it back together: one init, fragments sorted by
their decode time (tfdt), duplicates and overlaps dropped, and reports the gaps it finds.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path


def boxes(b: bytes, o: int = 0, end: int | None = None) -> Iterator[tuple[str, int, int, int]]:
    """(type, start, payload start, end) of each box in b[o:end]; stops at a truncated box."""
    end = len(b) if end is None else end
    while o + 8 <= end:
        size, kind = struct.unpack(">I4s", b[o:o + 8])
        head = 8
        if size == 1:
            if o + 16 > end:
                return
            size = struct.unpack(">Q", b[o + 8:o + 16])[0]
            head = 16
        elif size == 0:
            size = end - o
        if size < head or o + size > end:
            return
        yield kind.decode("latin1"), o, o + head, o + size
        o += size


def _child(b: bytes, c: int, e: int, kind: str) -> tuple[int, int] | None:
    for k, _s, cc, ee in boxes(b, c, e):
        if k == kind:
            return cc, ee
    return None


def _path(b: bytes, c: int, e: int, *kinds: str) -> tuple[int, int] | None:
    r: tuple[int, int] | None = (c, e)
    for k in kinds:
        if r is None:
            return None
        r = _child(b, r[0], r[1], k)
    return r


@dataclass
class Init:
    data: bytes
    timescale: int = 1
    pixels: int = 0  # width × height of the video track (0 for audio): the better quality wins a duplicate
    default_duration: int = 0  # trex default_sample_duration


def parse_init(data: bytes) -> Init:
    init = Init(data)
    moov = _child(data, 0, len(data), "moov")
    if not moov:
        return init
    trak = _child(data, *moov, "trak")
    if trak:
        mdhd = _path(data, *trak, "mdia", "mdhd")
        if mdhd:
            c = mdhd[0]
            init.timescale = struct.unpack(">I", data[c + (20 if data[c] == 1 else 12):][:4])[0] or 1
        tkhd = _child(data, *trak, "tkhd")
        if tkhd:
            w, h = struct.unpack(">II", data[tkhd[1] - 8:tkhd[1]])
            init.pixels = (w >> 16) * (h >> 16)
    trex = _path(data, *moov, "mvex", "trex")
    if trex:
        init.default_duration = struct.unpack(">I", data[trex[0] + 12:trex[0] + 16])[0]
    return init


@dataclass
class Fragment:
    tfdt: int
    duration: int  # in the track's timescale; 0 when the fragment doesn't say
    data: bytes  # moof + mdat (and the boxes that belong to them: styp, sidx, prft, emsg)
    init: int  # index into the inits seen


def _fragment_times(b: bytes, c: int, e: int, default_duration: int) -> tuple[int, int] | None:
    traf = _child(b, c, e, "traf")
    if not traf:
        return None
    tfdt = _child(b, *traf, "tfdt")
    if not tfdt:
        return None
    v = b[tfdt[0]]
    t = struct.unpack(">Q" if v == 1 else ">I", b[tfdt[0] + 4:tfdt[0] + (12 if v == 1 else 8)])[0]
    dflt = default_duration
    tfhd = _child(b, *traf, "tfhd")
    if tfhd:
        flags = int.from_bytes(b[tfhd[0] + 1:tfhd[0] + 4], "big")
        o = tfhd[0] + 8 + (8 if flags & 0x01 else 0) + (4 if flags & 0x02 else 0)
        if flags & 0x08:
            dflt = struct.unpack(">I", b[o:o + 4])[0]
    dur = 0
    for k, _s, cc, _ee in boxes(b, *traf):
        if k != "trun":
            continue
        flags = int.from_bytes(b[cc + 1:cc + 4], "big")
        n = struct.unpack(">I", b[cc + 4:cc + 8])[0]
        o = cc + 8 + (4 if flags & 0x01 else 0) + (4 if flags & 0x04 else 0)
        if not flags & 0x100:
            dur += n * dflt
            continue
        step = 4 * sum(1 for f in (0x100, 0x200, 0x400, 0x800) if flags & f)
        for i in range(n):
            dur += struct.unpack(">I", b[o + i * step:o + i * step + 4])[0]
    return t, dur


@dataclass
class Track:
    inits: list[Init] = field(default_factory=list)
    fragments: list[Fragment] = field(default_factory=list)


def read_chunks(chunks: Iterable[bytes]) -> Track:
    """Split appended chunks (in append order) into inits and fragments."""
    tr = Track()
    current = -1
    lead = b""  # styp/sidx/prft/emsg waiting for their moof
    moof: tuple[bytes, tuple[int, int] | None] | None = None
    for chunk in chunks:
        head = b""
        for k, s, c, e in boxes(chunk):
            if k in ("ftyp", "moov"):
                head += chunk[s:e]
                if k == "moov":
                    init = parse_init(head)
                    same = next((i for i, x in enumerate(tr.inits) if x.data == init.data), None)
                    if same is None:
                        tr.inits.append(init)
                        same = len(tr.inits) - 1
                    current, head = same, b""
            elif k == "moof":
                dd = tr.inits[current].default_duration if current >= 0 else 0
                moof = (lead + chunk[s:e], _fragment_times(chunk, c, e, dd))
                lead = b""
            elif k == "mdat" and moof is not None:
                data, times = moof
                moof = None
                if times is not None and current >= 0:
                    tr.fragments.append(Fragment(times[0], times[1], data + chunk[s:e], current))
            elif k in ("styp", "sidx", "prft", "emsg"):
                lead += chunk[s:e]
    return tr


@dataclass
class Joined:
    runs: list[tuple[Init, list[Fragment]]]  # consecutive fragments sharing one init
    gaps: list[tuple[float, float]]  # (start s, length s) of holes longer than half a second
    seconds: float


def join(tr: Track) -> Joined:
    """Fragments in decode order, one per time slot (the best quality when the player fetched a slot twice)."""
    if not tr.inits or not tr.fragments:
        raise ValueError("no media was captured")
    rank = {i: (x.pixels, i) for i, x in enumerate(tr.inits)}
    best: dict[int, Fragment] = {}
    for f in tr.fragments:
        old = best.get(f.tfdt)
        if old is None or rank[f.init] > rank[old.init]:
            best[f.tfdt] = f
    scale = tr.inits[0].timescale
    kept: list[Fragment] = []
    gaps: list[tuple[float, float]] = []
    end = None
    for t in sorted(best):
        f = best[t]
        # Mostly a repeat of the previous one (renditions cut at other points): drop it. Edges that overlap by a
        # few samples (AAC fragments do) are normal and kept.
        if end is not None and f.duration and end - t > f.duration // 2:
            continue
        if end is not None and t - end > scale // 2:
            gaps.append((end / scale, (t - end) / scale))
        kept.append(f)
        end = t + f.duration if f.duration else t
    runs: list[tuple[Init, list[Fragment]]] = []
    for f in kept:
        if runs and runs[-1][0] is tr.inits[f.init]:
            runs[-1][1].append(f)
        else:
            runs.append((tr.inits[f.init], [f]))
    first = kept[0].tfdt
    return Joined(runs, gaps, ((end or first) - first) / scale)


def write_runs(j: Joined, out: Path) -> list[Path]:
    """One file per run (just `out` when the quality never changed)."""
    files = []
    for n, (init, frags) in enumerate(j.runs):
        p = out if len(j.runs) == 1 else out.with_name(f"{out.stem}.{n:03d}{out.suffix}")
        with p.open("wb") as f:
            f.write(init.data)
            for fr in frags:
                f.write(fr.data)
        files.append(p)
    return files


def ranges(tr: Track) -> list[tuple[float, float]]:
    """Seconds (the stream's clock) the fragments of a track cover, merged."""
    if not tr.inits:
        return []
    scale = tr.inits[0].timescale
    out: list[list[float]] = []
    for f in sorted(tr.fragments, key=lambda f: f.tfdt):
        s, e = f.tfdt / scale, (f.tfdt + f.duration) / scale
        if out and s <= out[-1][1] + 0.05:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(a, b) for a, b in out]


def intersect(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    """Times in both lists of ranges."""
    out: list[list[float]] = []
    i = j = 0
    while i < len(a) and j < len(b):
        s, e = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if e > s:
            out.append([s, e])
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out
