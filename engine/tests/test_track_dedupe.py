"""The same subtitles are stored once per video (per language and kind)."""

from __future__ import annotations

from pathlib import Path

from app.api.common import make_test_client
from app.contracts import Cue, MediaRef, SubtitleTrack
from app.subtitles.dedupe import remove_duplicates
from app.subtitles.sessions import ingest_and_store
from app.subtitles.store import load_tracks, save_track

KO = "1\n00:00:01,000 --> 00:00:02,000\n그럴 리가요\n\n2\n00:00:03,000 --> 00:00:04,000\n첫 몇 회는 이미 완성했는데요\n"
KO_RESPLIT = "1\n00:00:01,000 --> 00:00:04,000\n그럴 리가요\n첫 몇 회는 이미 완성했는데요\n"
EN = "1\n00:00:01,000 --> 00:00:02,000\nNo way.\n"


def test_uploading_the_same_subtitles_again_keeps_one_copy(tmp_path: Path) -> None:
    client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.media.upsert(MediaRef(mediaId="m1", source="site", title="Show"), "ko")
    with client:
        first = ingest_and_store(ctx, "m1", {"format": "srt", "lang": "ko", "kind": "human", "body": KO}, "a")
        ctx.media.add_track("b", "m1", "ko", "human", None)  # what the upload route does before processing
        again = ingest_and_store(ctx, "m1", {"format": "srt", "lang": "ko", "kind": "human", "body": KO_RESPLIT}, "b")
        ingest_and_store(ctx, "m1", {"format": "srt", "lang": "en", "kind": "human", "body": EN}, "c")
        ingest_and_store(ctx, "m1", {"format": "srt", "lang": "ko", "kind": "auto", "body": KO}, "d")
        assert again.id == first.id == "a"
        assert sorted(t.id for t in load_tracks(ctx.db, "m1")) == ["a", "c", "d"]


def test_stored_duplicates_are_removed_keeping_the_translated_copy(tmp_path: Path) -> None:
    _client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.media.upsert(MediaRef(mediaId="m1", source="site", title="Show"), "ko")
    cues = [Cue(id="1", startMs=0, endMs=1000, text="그럴 리가요")]
    for tid in ("old", "mid", "new"):
        save_track(ctx.db, "m1", SubtitleTrack(id=tid, lang="ko", kind="human", cues=cues))
    save_track(ctx.db, "m1", SubtitleTrack(id="mid-mt-en", lang="en", kind="mt",
                                           cues=[Cue(id="1", startMs=0, endMs=1000, text="No way.")]), origin="mt")
    save_track(ctx.db, "m1", SubtitleTrack(id="other", lang="ko", kind="human",
                                           cues=[Cue(id="1", startMs=0, endMs=1000, text="다른 대사")]))
    assert remove_duplicates(ctx.db) == 2
    assert sorted(t.id for t in load_tracks(ctx.db, "m1")) == ["mid", "mid-mt-en", "other"]
    assert remove_duplicates(ctx.db) == 0
