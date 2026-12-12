from app.contracts import SubtitleTrack
from app.subtitles.stage import EchoStage, StageContext, discover_stages, run_pipeline


def _track() -> SubtitleTrack:
    return SubtitleTrack(id="t1", lang="ja", kind="human")


def test_stage_order() -> None:
    found = discover_stages()
    assert [n for n, _, _ in found] == [10, 20, 30, 40, 50, 60]
    assert [s.name for _, _, s in found] == [
        "parse",
        "clean",
        "detect_language",
        "tokenize",
        "annotate",
        "translate",
    ]


def test_default_pipeline_passthrough() -> None:
    t = _track()
    assert run_pipeline(t, StageContext()) == t


def test_echo_pipeline() -> None:
    ctx = StageContext()
    t = _track()
    assert run_pipeline(t, ctx, [EchoStage(), EchoStage()]) == t
    assert ctx.trace == ["echo", "echo"]
