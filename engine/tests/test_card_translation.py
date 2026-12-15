"""A card saved with a merged multi-line machine translation gets its own line translated."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from app.ai import runtime
from app.api.common import make_test_client
from app.contracts import Cue, MediaRef, SubtitleTrack
from app.subtitles.store import save_track

KO = ["첫 글자에서 막힌 거야?", "그럴 리가요", "첫 몇 회는 이미 완성했는데요", "어떤 제목을 달아야 할지 고민이네요"]
EN = ["It's blocked by the first letter?", "Maybe I've", "already done the first few, and I'm just",
      "wondering what to call it."]
MERGED = "Maybe I've already done the first few, and I'm just wondering what to call it."


def _setup(tmp_path: Path) -> tuple[Any, Any]:
    client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.media.upsert(MediaRef(mediaId="m1", source="generic", title="Show"), "ko")
    times = [(204526, 206390), (206487, 208390), (208393, 211780), (211780, 214820)]
    save_track(ctx.db, "m1", SubtitleTrack(id="t", lang="ko", kind="human", cues=[
        Cue(id=f"k{i}", startMs=s, endMs=e, text=t) for i, ((s, e), t) in enumerate(zip(times, KO, strict=True))]))
    save_track(ctx.db, "m1", SubtitleTrack(id="t-mt-en", lang="en", kind="mt", cues=[
        Cue(id=f"e{i}", startMs=s, endMs=e, text=t) for i, ((s, e), t) in enumerate(zip(times, EN, strict=True))]),
        origin="mt")
    return client, ctx


def _wait(ctx: Any, card_id: str, want: str) -> str:
    for _ in range(100):
        r = ctx.db.query_one("SELECT translation FROM card WHERE id=?", (card_id,))
        if r["translation"] == want:
            break
        time.sleep(0.05)
    return str(r["translation"])


def test_merged_translation_is_replaced_by_the_lines_own(tmp_path: Path) -> None:
    client, ctx = _setup(tmp_path)
    runtime.set_override("mt", lambda texts, src, tgt: [{"그럴 리가요": "No way."}.get(t, t) for t in texts])
    try:
        with client:
            r = client.post("/api/v1/cards", json={
                "template": "sentence", "sentence": "그럴 리가요", "translation": MERGED,
                "media": {"mediaId": "m1", "source": "generic"}, "startMs": 206487, "endMs": 208390})
            assert r.status_code == 200
            card = r.json()["card"]
            assert card["lang"] == "ko"
            assert next(t["surface"] for t in card["tokens"] if t["isWord"]) == "그럴"
            assert any(t.get("reading") for t in card["tokens"])
            assert _wait(ctx, r.json()["card"]["id"], "No way.") == "No way."
            # a translation that fits its line is left alone
            ok = client.post("/api/v1/cards", json={
                "template": "sentence", "sentence": KO[0], "translation": EN[0],
                "media": {"mediaId": "m1", "source": "generic"}, "startMs": 204526, "endMs": 206390}).json()["card"]
            from app.learning.card_translation import queue_if_merged, repair_all

            assert queue_if_merged(ctx, ok["id"]) is None
            assert repair_all(ctx) == 0
    finally:
        runtime.set_override("mt", None)
