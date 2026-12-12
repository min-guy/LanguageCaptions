from app.jobs.registry import discover_kinds


def test_echo_kind_discovered() -> None:
    kinds = discover_kinds()
    assert "echo" in kinds
    assert kinds["echo"]({"a": 1}) == {"a": 1}
