"""After live subtitles, the whole episode is transcribed properly once a video file of it is on this computer."""

from __future__ import annotations

from pathlib import Path

from app.ai.live_asr import queue_full_transcribe
from app.api.common import make_test_client
from app.media.identity import link


def test_whole_episode_transcription_is_queued_for_the_linked_download(tmp_path: Path) -> None:
    _, app = make_test_client(tmp_path / "data")  # no lifespan: jobs stay queued
    engine = app.state.engine
    video = tmp_path / "Episode 1.mp4"
    video.write_bytes(b"x")
    engine.db.execute("INSERT INTO media(id, source, title) VALUES ('site:1', 'site', 'Joy of Life')")
    assert queue_full_transcribe(engine, "site:1", "zh") is None  # streamed only: no file to transcribe
    engine.db.execute("INSERT INTO media(id, source, title, local_path) VALUES ('dl', 'local', 'Episode 1', ?)", (str(video),))
    link(engine, "dl", "site:1", "offline_copy")
    jid = queue_full_transcribe(engine, "site:1", "zh")
    job = engine.jobs.get(jid)
    assert job is not None and job.kind == "transcribe" and job.mediaId == "dl" and job.payload == {"mediaId": "dl", "lang": "zh"}
    assert queue_full_transcribe(engine, "site:1", "zh") is None  # already queued
