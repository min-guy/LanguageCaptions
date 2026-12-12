from app.langpacks import EchoLanguagePack, LanguagePack, discover, get_pack
from app.langpacks.registry import reset


def test_echo_pack_tokenizes_on_whitespace() -> None:
    pack = EchoLanguagePack()
    assert isinstance(pack, LanguagePack)
    toks = pack.tokenize("Hello  big\tworld")
    assert [t.surface for t in toks] == ["Hello", "big", "world"]
    assert [(t.start, t.end) for t in toks] == [(0, 5), (7, 10), (11, 16)]
    assert toks[0].lemma == "hello"
    assert pack.group(toks) is toks
    assert pack.reading(toks[0]) is None
    assert pack.inflection_note(toks[0], "en") is None
    assert pack.normalize("é") == "é"


def test_registry_discovers_subpackages(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import app.langpacks as lp

    pkg = tmp_path / "xx"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        "from app.langpacks.echo import EchoLanguagePack\n"
        "class P(EchoLanguagePack):\n    code = 'xx'\n"
        "PACK = P()\n"
    )
    monkeypatch.setattr(lp, "__path__", [*lp.__path__, str(tmp_path)])
    reset()
    try:
        assert get_pack("xx").code == "xx"
        assert "xx" in discover()
    finally:
        reset()
