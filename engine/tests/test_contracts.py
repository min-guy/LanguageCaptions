import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from app.contracts import (
    CONTRACT_VERSION,
    Cue,
    LookupResult,
    Token,
    WsClientEvent,
    WsServerEvent,
)

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "contracts" / "schema"


def _token() -> dict:
    return {
        "surface": "食べた",
        "lemma": "食べる",
        "pos": "verb",
        "start": 0,
        "end": 3,
        "isWord": True,
        "state": "learning",
        "reading": "たべた",
        "inflection": "past",
    }


def test_contract_version_matches_schema() -> None:
    assert CONTRACT_VERSION == 2
    assert json.loads((SCHEMA_DIR / "version.json").read_text(encoding="utf-8"))["const"] == CONTRACT_VERSION


def test_token_and_cue_round_trip() -> None:
    cue_data = {
        "id": "c1",
        "startMs": 1000,
        "endMs": 2500,
        "text": "食べた",
        "tokens": [_token()],
        "translation": "ate",
        "words": [{"startMs": 1000, "endMs": 1800, "i": 0}],
    }
    cue = Cue.model_validate(cue_data)
    assert isinstance(cue.tokens[0], Token)  # type: ignore[index]
    assert cue.model_dump(mode="json", exclude_none=True) == cue_data


def test_lookup_result_round_trip() -> None:
    data = {
        "token": _token(),
        "entries": [
            {
                "lemma": "食べる",
                "reading": "たべる",
                "senses": [{"gloss": "to eat", "glossLang": "en", "source": "jmdict"}],
            }
        ],
        "sourceChain": ["dict", "llm"],
        "seenCount": 3,
        "examples": [{"cueText": "食べた", "mediaTitle": "Ep1", "mediaId": "m1", "startMs": 10}],
    }
    result = LookupResult.model_validate(data)
    assert result.model_dump(mode="json", exclude_none=True) == data


def test_invalid_lang_rejected() -> None:
    with pytest.raises(ValidationError):
        LookupResult.model_validate(
            {
                "token": _token(),
                "entries": [
                    {"lemma": "x", "senses": [{"gloss": "g", "glossLang": "xx", "source": "s"}]}
                ],
                "sourceChain": [],
                "seenCount": 0,
                "examples": [],
            }
        )


def test_ws_events_discriminated_union() -> None:
    client = TypeAdapter(WsClientEvent)
    ev = client.validate_python(
        {
            "type": "session.playback",
            "payload": {"sessionId": "s", "timeMs": 5, "rate": 1.0, "paused": False},
        }
    )
    assert ev.root.type == "session.playback"  # type: ignore[union-attr]
    pcm = client.validate_python(
        {
            "type": "audio.pcm",
            "payload": {
                "sessionId": "s",
                "seq": 0,
                "timestampMs": 0,
                "sampleRate": 16000,
                "channels": 1,
                "format": "s16le",
                "byteLength": 640,
            },
        }
    )
    assert pcm.root.type == "audio.pcm"  # type: ignore[union-attr]
    server = TypeAdapter(WsServerEvent)
    assert server.validate_python({"type": "models.changed", "payload": {"modelIds": ["a"]}})
    with pytest.raises(ValidationError):
        server.validate_python({"type": "nope", "payload": {}})
