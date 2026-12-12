import pytest
from test_dictionary_support import build_fixture

from app import cli


def test_lookup_cli_echo_fallback(tmp_path, capsys, monkeypatch):
    db = build_fixture(tmp_path / "dict.db")
    from app.langpacks import registry

    monkeypatch.setattr(registry, "discover", dict)  # force the Echo fallback
    assert cli.main(["lookup", "ko", "먹다 사랑", "--db", str(db), "-H", "en,de"]) == 0
    out = capsys.readouterr().out
    assert "먹다" in out and "to eat" in out and "essen" in out


def test_registry_and_missing_db(tmp_path, capsys):
    assert "lookup" in cli.COMMANDS

    @cli.command("noop-test")
    def _noop(ns):  # type: ignore[no-untyped-def]
        return 0

    try:
        assert cli.main(["noop-test"]) == 0
    finally:
        cli.COMMANDS.pop("noop-test")
    assert cli.main(["lookup", "ja", "猫", "--db", str(tmp_path / "x.db")]) == 2
    assert "dict.db not found" in capsys.readouterr().err


@pytest.mark.download
def test_sources_reachable():
    import urllib.request

    from test_dictionary_support import pipeline_module

    for s in pipeline_module("sources").static_sources()[:2]:
        req = urllib.request.Request(s.url, method="HEAD", headers={"User-Agent": "lla-test"})
        assert urllib.request.urlopen(req, timeout=30).status == 200
