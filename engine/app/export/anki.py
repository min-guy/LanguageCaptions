"""8E: Anki export — `.apkg` files (genanki) and direct push to a running Anki via AnkiConnect.

One note type "LLA Sentence" (Sentence, Reading/Word, Translation, Notes, Audio, Image, Source); card IDs are
stable (guid = our card id) so re-exporting updates notes instead of duplicating them.
"""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Any

import httpx

MODEL_ID = 1_607_392_319
DECK_BASE_ID = 2_059_400_110
FIELDS = ["Sentence", "Word", "Translation", "Notes", "Audio", "Image", "Source"]
FRONT = '<div class="s">{{Sentence}}</div>{{Audio}}'
BACK = ('{{FrontSide}}<hr id=answer><div class="w">{{Word}}</div><div class="t">{{Translation}}</div>'
        '<div class="n">{{Notes}}</div>{{Image}}<div class="src">{{Source}}</div>')
CSS = (".card{font-family:sans-serif;font-size:22px;text-align:center}.s{font-size:28px}"
       ".t{color:#666}.src{font-size:12px;color:#999}img{max-width:100%}")


def _rows(engine: Any, lang: str | None, card_ids: list[str] | None) -> list[dict[str, Any]]:
    sql = ("SELECT c.*, l.lemma, l.reading, l.lang AS lex_lang, m.title AS media_title, m.lang AS media_lang "
           "FROM card c LEFT JOIN lexeme l ON l.id=c.lexeme_id LEFT JOIN media m ON m.id=c.media_id")
    where, args = [], []
    if card_ids:
        where.append(f"c.id IN ({','.join('?' * len(card_ids))})")
        args += card_ids
    if lang:
        where.append("COALESCE(l.lang, m.lang)=?")
        args.append(lang)
    if where:
        sql += " WHERE " + " AND ".join(where)
    return [dict(r) for r in engine.db.query(sql + " ORDER BY c.created_at", tuple(args))]


def _fields(r: dict[str, Any], audio: str | None, image: str | None) -> list[str]:
    word = html.escape(r.get("lemma") or "")
    if r.get("reading") and r.get("reading") != r.get("lemma"):
        word += f" [{html.escape(r['reading'])}]"
    src = html.escape(r.get("media_title") or "")
    if r.get("start_ms") is not None:
        s = int(r["start_ms"]) // 1000
        src += f" {s // 3600:d}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f" {s // 60:d}:{s % 60:02d}"
    return [html.escape(r["sentence"]), word, html.escape(r.get("translation") or ""),
            html.escape(r.get("notes") or ""), f"[sound:{audio}]" if audio else "",
            f'<img src="{image}">' if image else "", src.strip()]


def _media_name(card_id: str, path: str | None) -> str | None:
    if not path or not Path(path).is_file():
        return None
    return f"lla_{card_id}{Path(path).suffix}"


def export_apkg(engine: Any, out: Path, *, lang: str | None = None, card_ids: list[str] | None = None,
                deck_name: str | None = None) -> dict[str, Any]:
    """Write cards to an .apkg file with media; returns path and counts."""
    import genanki

    model = genanki.Model(MODEL_ID, "LLA Sentence", fields=[{"name": f} for f in FIELDS],
                          templates=[{"name": "Sentence", "qfmt": FRONT, "afmt": BACK}], css=CSS)
    name = deck_name or f"Language Learning::{lang or 'all'}"
    deck = genanki.Deck(DECK_BASE_ID + (sum(map(ord, name)) % 100000), name)
    files: list[str] = []
    rows = _rows(engine, lang, card_ids)
    for r in rows:
        audio = _media_name(r["id"], r.get("audio_path"))
        image = _media_name(r["id"], r.get("image_path"))
        tmp_dir = out.parent / f".{out.stem}-media"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        for nm, src in ((audio, r.get("audio_path")), (image, r.get("image_path"))):
            if nm and src:
                dst = tmp_dir / nm
                if not dst.exists():
                    dst.write_bytes(Path(src).read_bytes())
                files.append(str(dst))
        deck.add_note(genanki.Note(model=model, fields=_fields(r, audio, image), guid=genanki.guid_for(r["id"]),
                                   tags=[t for t in (r.get("lex_lang") or r.get("media_lang"), r["template"]) if t]))
    out.parent.mkdir(parents=True, exist_ok=True)
    genanki.Package(deck, media_files=files).write_to_file(str(out))
    for f in files:
        Path(f).unlink(missing_ok=True)
    tmp = out.parent / f".{out.stem}-media"
    if tmp.exists():
        tmp.rmdir()
    return {"path": str(out), "notes": len(rows), "media": len(files)}


ANKI_CONNECT = "http://127.0.0.1:8765"


def _ac(action: str, **params: Any) -> Any:
    r = httpx.post(ANKI_CONNECT, json={"action": action, "version": 6, "params": params}, timeout=30)
    data = r.json()
    if data.get("error"):
        raise RuntimeError(f"AnkiConnect: {data['error']}")
    return data.get("result")


def push_ankiconnect(engine: Any, *, lang: str | None = None, card_ids: list[str] | None = None,
                     deck_name: str | None = None) -> dict[str, Any]:
    """Add notes to a running Anki (AnkiConnect add-on). Local only (127.0.0.1)."""
    name = deck_name or f"Language Learning::{lang or 'all'}"
    try:
        _ac("createDeck", deck=name)
        if "LLA Sentence" not in (_ac("modelNames") or []):
            _ac("createModel", modelName="LLA Sentence", inOrderFields=FIELDS, css=CSS,
                cardTemplates=[{"Name": "Sentence", "Front": FRONT, "Back": BACK}])
    except httpx.HTTPError as e:
        raise RuntimeError("Anki is not running or the AnkiConnect add-on is not installed") from e
    added = skipped = 0
    for r in _rows(engine, lang, card_ids):
        audio = _media_name(r["id"], r.get("audio_path"))
        image = _media_name(r["id"], r.get("image_path"))
        for nm, src in ((audio, r.get("audio_path")), (image, r.get("image_path"))):
            if nm and src:
                _ac("storeMediaFile", filename=nm, data=base64.b64encode(Path(src).read_bytes()).decode())
        note = {"deckName": name, "modelName": "LLA Sentence",
                "fields": dict(zip(FIELDS, _fields(r, audio, image), strict=True)),
                "tags": ["lla", f"lla:{r['id']}"], "options": {"allowDuplicate": False}}
        try:
            _ac("addNote", note=note)
            added += 1
        except RuntimeError as e:
            if "duplicate" not in str(e).lower():
                raise
            skipped += 1
    return {"added": added, "skipped": skipped, "deck": name}
