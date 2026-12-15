"""Debug CLI: `uv run python -m app.cli <command> ...`.

Subcommands live in a registry; other modules add theirs with `@command("name")`:

    @command("lookup", help="...", args=lambda p: p.add_argument(...))
    def run(ns: argparse.Namespace) -> int: ...
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Command:
    """A registered CLI sub-command."""
    name: str
    help: str
    configure: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace], int]


COMMANDS: dict[str, Command] = {}


def command(
    name: str,
    *,
    help: str = "",
    args: Callable[[argparse.ArgumentParser], None] = lambda p: None,
) -> Callable[[Callable[[argparse.Namespace], int]], Callable[[argparse.Namespace], int]]:
    """Decorator registering a CLI sub-command."""
    def deco(fn: Callable[[argparse.Namespace], int]) -> Callable[[argparse.Namespace], int]:
        COMMANDS[name] = Command(name, help, args, fn)
        return fn

    return deco


# ------------------------------------------------------------------ lookup
def _lookup_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("lang")
    p.add_argument("sentence")
    p.add_argument("--help-lang", "-H", default="en,de,ru", help="comma separated help languages")
    p.add_argument("--db", help="dict.db path (default: $LLA_DICT_DB or <data dir>/dict.db)")


def _get_pack(lang: str):  # type: ignore[no-untyped-def]
    from app.langpacks.echo import EchoLanguagePack
    from app.langpacks.registry import get_pack

    try:
        return get_pack(lang)
    except KeyError:
        print(f"[no language pack for {lang!r}; using whitespace tokenizer]", file=sys.stderr)
        return EchoLanguagePack()


@command("lookup", help='tokenize a sentence and look every word up', args=_lookup_args)
def _lookup(ns: argparse.Namespace) -> int:
    from app.dictionary import DictionaryService

    svc = DictionaryService(ns.db)
    if not svc.available:
        print(f"dict.db not found at {svc.path}; build it with `uv run dictpipe build --sample` "
              "in data-pipeline/", file=sys.stderr)
        return 2
    pack = _get_pack(ns.lang)
    helps = [h for h in ns.help_lang.split(",") if h and h != ns.lang]
    for tok in pack.group(pack.tokenize(pack.normalize(ns.sentence))):
        if not tok.isWord:
            continue
        reading = pack.reading(tok)
        print(f"{tok.surface}  (lemma {tok.lemma}, reading {reading or '-'}, pos {tok.pos})")
        for h in helps:
            t0 = time.perf_counter()
            hit = svc.lookup(ns.lang, tok.lemma, h, reading=reading, surface=tok.surface)
            ms = (time.perf_counter() - t0) * 1000
            chain = "+".join(hit.source_chain) or "-"
            print(f"  [{h}] {chain} {ms:.1f}ms")
            for e in hit.entries[:3]:
                gl = " / ".join(s.gloss for s in e.senses[:3])
                print(f"     {e.lemma} {e.reading or ''} {e.pos or ''} #{e.freqRank or '-'}: {gl}")
            if not hit.entries and hit.pivot_entries:
                e = hit.pivot_entries[0]
                print(f"     (pivot en) {e.lemma}: {e.senses[0].gloss}")
    return 0


# ------------------------------------------------------------------ download-check
def _dl_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("urls", nargs="+", help="page or stream URLs")


@command("download-check", help="what the downloader would fetch from each URL (no download)", args=_dl_args)
def _download_check(ns: argparse.Namespace) -> int:
    from pathlib import Path
    from tempfile import mkdtemp
    from types import SimpleNamespace

    from app.media import downloads as d

    eng = SimpleNamespace(media=SimpleNamespace(get=lambda _m: {}),
                          settings=SimpleNamespace(get=lambda: SimpleNamespace(targetLangs=[], helpLang="en", user={})))
    bad = 0
    for url in ns.urls:
        payload = {"url": url, "mediaId": "check"}
        opts = {**d.ytdlp_options(eng, payload, Path(mkdtemp())), "skip_download": True, "writesubtitles": False,
                "writeautomaticsub": False}
        try:
            info = d._ytdlp_fetch(eng, url, opts, "check")
            print(f"OK   {url}\n     {info.get('extractor')}: {info.get('title')!r}, format {info.get('format_id')} "
                  f"({info.get('height') or '?'}p, {info.get('vcodec')}), {info.get('duration') or '?'} s")
        except Exception as e:  # noqa: BLE001
            bad += 1
            msg = str(e)
            print(f"FAIL {url}\n     {d.friendly_error(msg) or ''} {d._short(msg)}")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    """Entry point of `engine-cli`."""
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="command", required=True)
    for cmd in COMMANDS.values():
        sp = sub.add_parser(cmd.name, help=cmd.help)
        cmd.configure(sp)
        sp.set_defaults(_run=cmd.run)
    ns = ap.parse_args(argv)
    return int(ns._run(ns))


if __name__ == "__main__":
    sys.exit(main())
