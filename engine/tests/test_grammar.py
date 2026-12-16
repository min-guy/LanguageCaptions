"""8F: grammar patterns."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.api.common import make_test_client
from app.contracts import MediaRef
from app.learning import grammar


@pytest.mark.parametrize(("lang", "text", "expected"), [
    ("ko", "집에 가고 싶어요", {"ko.want"}),
    ("ko", "나도 할 수 있어", {"ko.can"}),
    ("ko", "지금 가야 해", {"ko.must"}),
    ("ko", "비가 오니까 우산을 가져가", {"ko.because"}),
    ("ko", "내일 갈 거예요", {"ko.will"}),
    ("ko", "그런 것 같아요", {"ko.seems"}),
    ("ja", "日本に行きたい", {"ja.tai"}),
    ("ja", "今、本を読んでいる", {"ja.teiru"}),
    ("ja", "早く行かなきゃ", {"ja.must"}),
    ("ja", "ちょっと待ってください", {"ja.kudasai"}),
    ("zh", "我已经吃过了", {"zh.le", "zh.guo", "zh.yijing"}),
    ("zh", "他把门关上", {"zh.ba"}),
    ("zh", "天气越来越冷", {"zh.yue"}),
    ("de", "Ich habe das Buch gelesen", {"de.perfekt"}),
    ("de", "Ich komme nicht, weil ich krank bin", {"de.weil"}),
    ("de", "Ich würde gern kommen", {"de.konj2"}),
    ("ru", "Мне надо идти", {"ru.nado"}),
    ("ru", "Если хочешь, приходи", {"ru.esli"}),
    ("vi", "Tôi đã ăn cơm", {"vi.da"}),
    ("vi", "Anh có khỏe không?", {"vi.cokhong"}),
])
def test_patterns_found(lang: str, text: str, expected: set[str]) -> None:
    assert expected <= {p.id for p in grammar.find(lang, text)}


def test_plain_lines_have_none_of_the_specific_patterns() -> None:
    assert not {p.id for p in grammar.find("ko", "안녕하세요")} & {"ko.want", "ko.can", "ko.must"}
    assert grammar.find("en", "I want to go") == []
    assert grammar.find(None, "x") == []


def test_overview_and_status(tmp_path: Path) -> None:
    client, app = make_test_client(tmp_path / "data")
    ctx = app.state.engine
    ctx.media.upsert(MediaRef(mediaId="m1", source="local", title="Ep 1"), "ko")
    ctx.db.execute("INSERT INTO subtitle_track(id, media_id, lang, kind) VALUES ('t1','m1','ko','human')")
    ctx.db.execute("INSERT INTO subtitle_track(id, media_id, lang, kind) VALUES ('t2','m1','ko','mt')")
    for i, text in enumerate(["집에 가고 싶어요", "집에 가고 싶어요", "보고 싶어", "안녕"]):
        ctx.db.execute("INSERT INTO subtitle_line(track_id, idx, start_ms, end_ms, text) VALUES ('t1',?,?,?,?)",
                       (i, i * 1000, i * 1000 + 900, text))
    ctx.db.execute("INSERT INTO subtitle_line(track_id, idx, start_ms, end_ms, text) VALUES ('t2',0,0,900,'먹고 싶다')")
    with client:
        res = client.get("/api/v1/grammar", params={"lang": "ko"}).json()
        want = next(p for p in res["patterns"] if p["id"] == "ko.want")
        assert want["seen"] == 2 and want["videos"] == 1 and want["status"] == "new"  # repeats and MT not counted
        assert want["examples"][0] == {"mediaId": "m1", "title": "Ep 1", "startMs": 0, "endMs": 900, "text": "집에 가고 싶어요"}
        assert client.put("/api/v1/grammar/ko.want", json={"status": "known"}).status_code == 200
        assert next(p for p in client.get("/api/v1/grammar", params={"lang": "ko"}).json()["patterns"] if p["id"] == "ko.want")["status"] == "known"
        assert client.put("/api/v1/grammar/ko.nope", json={"status": "known"}).status_code == 404
