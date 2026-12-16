"""6D: title-based mirror links confirmed or undone by audio fingerprints."""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from app.api.common import make_test_client
from app.contracts import MediaRef
from app.hub import audio_in
from app.media import fingerprint, identity
from app.subtitles.identity import auto_link

pytestmark = pytest.mark.skipif(shutil.which("fpcalc") is None or shutil.which("ffmpeg") is None,
                                reason="needs fpcalc and ffmpeg")


def _audio(path: Path, src: str, *extra: str) -> Path:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *src.split("|"), *extra, "-ar", "16000", "-ac", "1",
                    str(path)], check=True)
    return path


def _feed(session_id: str, pcm: bytes, media_ms: float, wall0: float = 1_000_000) -> None:
    audio_in.log_playback(session_id, media_ms, 1.0, False, wall_ms=wall0)
    step = 16000 * 2  # 1 s chunks
    for i in range(0, len(pcm), step):
        audio_in.stream(session_id).push(audio_in.Chunk(wall0 + i / 2 / 16, pcm[i:i + step]))


def test_mirror_link_confirmed_or_undone(tmp_path: Path) -> None:
    ep = _audio(tmp_path / "ep.wav", "-f|lavfi|-i|anoisesrc=d=180:c=pink:seed=1:a=0.3|-f|lavfi|-i|"
                "aevalsrc=0.3*sin(2*PI*(300+200*sin(t*0.7+1))*t):d=180", "-filter_complex", "amix=inputs=2")
    other = _audio(tmp_path / "other.wav", "-f|lavfi|-i|sine=f=220:d=180|-f|lavfi|-i|anoisesrc=d=180:c=brown:seed=9:a=0.2",
                   "-filter_complex", "amix=inputs=2,volume=1+0.8*sin(t*1.3):eval=frame")
    _, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.media.upsert(MediaRef(mediaId="site:dl", source="site", title="Show EP 3"), "ko")
    ctx.db.execute("UPDATE media SET local_path=? WHERE id='site:dl'", (str(ep),))
    assert auto_link(ctx, "site:dl", "Show EP 3") is None

    with wave.open(str(ep)) as w:
        pcm = w.readframes(w.getnframes())
    with wave.open(str(other)) as w:
        wrong = w.readframes(w.getnframes())

    # a mirror with a 7 s longer intro: the same audio plays 7 s later in its own timeline
    ctx.media.upsert(MediaRef(mediaId="site:mirror", source="site", title="Show - Episode 3"), "ko")
    assert auto_link(ctx, "site:mirror", "Show - Episode 3") == "site:dl"
    _feed("s-mirror", pcm[60 * 32000:95 * 32000], 67_000)
    assert fingerprint.check(ctx, "s-mirror", "site:mirror") == "confirmed"
    assert identity.confirmed(ctx, "site:mirror")

    # a page whose title says episode 3 but plays something else
    ctx.media.upsert(MediaRef(mediaId="site:wrong", source="site", title="Show Ep. 3"), "ko")
    assert auto_link(ctx, "site:wrong", "Show Ep. 3") == "site:dl"
    _feed("s-wrong", wrong[60 * 32000:95 * 32000], 60_000)
    assert fingerprint.check(ctx, "s-wrong", "site:wrong") == "different"
    assert identity.canonical(ctx, "site:wrong") == "site:wrong"
    assert auto_link(ctx, "site:wrong", "Show Ep. 3") is None  # not linked again by its title
    assert identity.canonical(ctx, "site:mirror") == "site:dl"  # the confirmed mirror stays


def test_no_check_while_seeking(tmp_path: Path) -> None:
    sid = "s-seek"
    audio_in.log_playback(sid, 0, 1.0, False, wall_ms=2_000_000)
    audio_in.log_playback(sid, 500_000, 1.0, False, wall_ms=2_010_000)  # jumped
    audio_in.stream(sid).push(audio_in.Chunk(2_000_000, b"\0" * 32000 * 35))
    assert fingerprint.snippet(sid) is None
