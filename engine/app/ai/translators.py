"""Line-by-line subtitle translation with context (Gemini online, or a local llama.cpp model).

Sentence-level MT (NLLB) sees one sentence alone and its result is split back over the cues, so lines get
fragments or a neighbour's meaning. Here every cue is translated as its own line, in windows of numbered lines,
with the lines around the window (and the title) given as background: the translator knows who speaks and
what "it" refers to, and each line gets exactly one translation back.

Providers (user setting `translation.provider`):
  "gemini": Google's Gemini API with the user's own key (kept in `<data>/secrets/gemini.key`, never returned by
            the API); used only when online. A failed/limited request falls back to the local translator.
  "local":  the selected MT model when it runs on llama.cpp (Hy-MT2 translation models, or a chat LLM).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable
from typing import Any

from .llm_tasks import cache_get, cache_put, name
from .paths import data_dir

log = logging.getLogger(__name__)

WINDOW = 30        # lines translated per request
BEFORE = 6         # earlier lines given as background (with their translations)
AFTER = 3          # later lines given as background
GEMINI_MODEL = "gemini-flash-latest"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# Tried in order when the chosen model is busy (503), rate limited (429) or gone (404); each model has its own
# demand and free-tier quota, so a lighter one usually answers when another is overloaded.
GEMINI_BACKUPS = ("gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                  "gemini-flash-latest", "gemini-2.5-flash-lite")
_BUSY = (429, 500, 503, 504)
_sleep = time.sleep

LineTranslator = Callable[[list[str], str, str], list[str]]


# -- settings + key -----------------------------------------------------------------------------
def _key_file() -> Any:
    return data_dir() / "secrets" / "gemini.key"


def gemini_key() -> str | None:
    """The user's Gemini API key (env LLA_GEMINI_KEY wins), or None."""
    env = os.environ.get("LLA_GEMINI_KEY")
    if env:
        return env.strip()
    try:
        k = _key_file().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return k or None


def set_gemini_key(key: str | None) -> None:
    """Store (or with None/"" remove) the Gemini API key, readable by this user only."""
    f = _key_file()
    if not key:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key.strip())


def settings(engine: Any) -> dict[str, Any]:
    """`translation` user settings: provider ("local" | "gemini") and geminiModel."""
    try:
        user = engine.settings.get().user or {}
    except Exception:  # noqa: BLE001
        return {}
    t = user.get("translation") or {}
    return t if isinstance(t, dict) else {}


# -- prompt + parsing -----------------------------------------------------------------------------
def prompt(lines: list[str], src: str, tgt: str, *, before: list[tuple[str, str]], after: list[str],
           title: str | None = None, refs: list[str] | None = None, ref_lang: str | None = None) -> str:
    """One request: background (title, earlier lines with translations, later lines), then numbered lines.

    With `refs`, every line also carries the same moment's subtitle in a second language (`ref_lang`): two
    translations of the same dialogue settle what one leaves open (who speaks, politeness, dropped subjects)."""
    bg: list[str] = []
    if title:
        bg.append(f"Title: {title}")
    if before:
        bg.append("Earlier lines (with their translations):")
        bg += [f"- {s}  =>  {t}" if t else f"- {s}" for s, t in before]
    if after:
        bg.append("Lines that come next:")
        bg += [f"- {s}" for s in after]
    if refs is not None and ref_lang:
        numbered = "\n".join(f"{i + 1}. {t}" + (f"\n   [{name(ref_lang)}: {r}]" if r else "")
                             for i, (t, r) in enumerate(zip(lines, refs, strict=True)))
        head = "[Background Information]\n" + "\n".join(bg) + "\n\n" if bg else ""
        return (f"{head}The following {len(lines)} numbered lines are {name(src)} subtitles; under most of them, in "
                f"brackets, is the {name(ref_lang)} subtitle for the same moment. Both are translations of the same "
                f"dialogue: use them together to understand what is meant, then write each line in natural, "
                f"spoken {name(tgt)}, in the speaker's tone, keeping names as they are. Reply with exactly the same "
                f"numbering, one {name(tgt)} line per number, no brackets, and nothing else.\n\n[Source Text]\n"
                + numbered)
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(lines))
    head = "[Background Information]\n" + "\n".join(bg) + "\n\n" if bg else ""
    return (f"{head}Please translate the following {len(lines)} numbered {name(src)} subtitle lines into "
            f"{name(tgt)}, taking the background information into consideration. Translate every line on its "
            "own, in the speaker's tone, and keep names as they are. Reply with exactly the same numbering, one "
            "translated line per number, and nothing else.\n\n[Source Text]\n" + numbered)


_NUM = re.compile(r"^\s*(\d+)\s*[.)：:]\s*(.*)$")


def parse_numbered(reply: str, n: int) -> list[str | None]:
    """The translation of each of `n` numbered lines (None where the reply has none)."""
    got: dict[int, str] = {}
    for line in reply.splitlines():
        m = _NUM.match(line)
        if m and m.group(2).strip():
            k = int(m.group(1)) - 1
            if 0 <= k < n and k not in got:
                got[k] = m.group(2).strip()
    return [got.get(k) for k in range(n)]


# -- providers ----------------------------------------------------------------------------------
class TranslatorError(RuntimeError):
    """A translator could not translate a window (network, quota, bad reply)."""


def gemini_window(lines: list[str], src: str, tgt: str, *, before: list[tuple[str, str]], after: list[str],
                  title: str | None, key: str, model: str = GEMINI_MODEL, **extra: Any) -> list[str]:
    """Translate one window with Gemini, moving to a backup model when the chosen one is busy."""
    return gemini_call(lines, src, tgt, before=before, after=after, title=title, key=key, model=model, **extra)[0]


def gemini_call(lines: list[str], src: str, tgt: str, *, before: list[tuple[str, str]], after: list[str],
                title: str | None, key: str, model: str = GEMINI_MODEL, **extra: Any) -> tuple[list[str], str]:
    """(translations, model that answered). The chosen model gets one retry after a short wait; then each backup
    model is tried once. Errors other than busy / rate limited / unknown model stop at once (bad key, bad request)."""
    models = [model, *(m for m in GEMINI_BACKUPS if m != model)]
    first: TranslatorError | None = None
    for i, m in enumerate(models):
        for attempt in range(2 if i == 0 else 1):
            if attempt:
                _sleep(3)
            try:
                return _gemini_once(lines, src, tgt, before=before, after=after, title=title, key=key, model=m,
                                    **extra), m
            except _GeminiBusy as e:
                first = first or TranslatorError(str(e))
                if e.status == 404:
                    break
    assert first is not None
    raise first


class _GeminiBusy(TranslatorError):
    def __init__(self, msg: str, status: int) -> None:
        super().__init__(msg)
        self.status = status


def _gemini_once(lines: list[str], src: str, tgt: str, *, before: list[tuple[str, str]], after: list[str],
                 title: str | None, key: str, model: str, **extra: Any) -> list[str]:
    """One request to one Gemini model (JSON array reply, one string per line)."""
    from app.net import NetworkUnavailable, get_gateway

    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt(lines, src, tgt, before=before, after=after,
                                                                 title=title, **extra)}]}],
        "generationConfig": {
            "temperature": 0.2, "responseMimeType": "application/json",
            "responseSchema": {"type": "ARRAY", "items": {"type": "STRING"},
                               "minItems": len(lines), "maxItems": len(lines)},
        },
    }
    try:
        r = get_gateway().request("POST", GEMINI_URL.format(model=model), json=body, timeout=120,
                                  headers={"x-goog-api-key": key})
    except NetworkUnavailable as e:
        raise TranslatorError(f"Gemini unreachable: {e}") from e
    if r.status_code != 200:
        msg = ""
        try:
            msg = str(r.json().get("error", {}).get("message", ""))[:200]
        except ValueError:
            pass
        text = f"Gemini error {r.status_code} ({model}){': ' + msg if msg else ''}"
        if r.status_code in (*_BUSY, 404):
            raise _GeminiBusy(text, r.status_code)
        raise TranslatorError(text)
    try:
        text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
        arr = json.loads(text)
    except (KeyError, IndexError, ValueError, TypeError) as e:
        raise TranslatorError("Gemini sent an unreadable reply") from e
    if not isinstance(arr, list) or len(arr) != len(lines):
        raise TranslatorError(f"Gemini returned {len(arr) if isinstance(arr, list) else '?'} lines for {len(lines)}")
    return [str(x).strip() for x in arr]


def local_window(lines: list[str], src: str, tgt: str, *, before: list[tuple[str, str]], after: list[str],
                 title: str | None, refs: list[str] | None = None, ref_lang: str | None = None) -> list[str]:
    """Translate one window with the local llama.cpp MT model; missing lines are retried one by one."""
    from app.ai import runtime

    item = runtime.model_for("mt")
    msgs = [{"role": "user", "content": prompt(lines, src, tgt, before=before, after=after, title=title,
                                               refs=refs, ref_lang=ref_lang)}]
    reply = runtime.chat_with(item, msgs, max_tokens=80 * len(lines) + 200, temperature=0.2)
    got = parse_numbered(reply, len(lines))
    for k, g in enumerate(got):
        if g is None:
            single = prompt([lines[k]], src, tgt, before=before + [(lines[j], got[j] or "") for j in range(k)],
                            after=lines[k + 1:k + 3], title=title,
                            refs=[refs[k]] if refs is not None else None, ref_lang=ref_lang)
            one = parse_numbered(runtime.chat_with(item, [{"role": "user", "content": single}],
                                                   max_tokens=200, temperature=0.2), 1)[0]
            got[k] = one or ""
    return [g or "" for g in got]


def local_available() -> bool:
    """Whether the selected local MT model is a llama.cpp model (can use context)."""
    from app.ai import runtime

    if "mt_lines" in runtime._overrides:
        return True
    try:
        return runtime.model_for("mt").entry.backend == "llamacpp"
    except Exception:  # noqa: BLE001
        return False


def choose(engine: Any) -> tuple[str, Any] | None:
    """The line translator to use ("gemini" | "local", window fn), or None (sentence MT with NLLB)."""
    from app.ai import runtime
    from app.ai.state import offline_mode

    s = settings(engine)
    key = gemini_key()
    local = local_available()
    local_fn = runtime._overrides.get("mt_lines", local_window)
    if s.get("provider") == "gemini" and key and not offline_mode():
        model = str(s.get("geminiModel") or GEMINI_MODEL)
        gem = runtime._overrides.get("gemini", None)

        def gemini_fn(lines: list[str], src: str, tgt: str, **kw: Any) -> list[str]:
            if gem is not None:
                return list(gem(lines, src, tgt, **kw))
            return gemini_window(lines, src, tgt, key=key, model=model, **kw)
        return "gemini", (gemini_fn, local_fn if local else None)
    if local:
        return "local", (local_fn, None)
    return None


def translate_lines(engine: Any, lines: list[str], src: str, tgt: str, *, title: str | None = None,
                    on_window: Callable[[int, list[str]], None] | None = None,
                    refs: list[str] | None = None, ref_lang: str | None = None) -> tuple[list[str], dict[str, Any]]:
    """Translate every line (one result per line). Returns (translations, info about providers used).

    `refs` (one per line, "" where there is none) is a second language's subtitle for the same moments, shown to
    the line translators beside each line; sentence MT (the last fallback) uses the lines alone."""
    from app.ai import runtime

    picked = choose(engine)
    if picked is None:
        raise TranslatorError("no line translator available")
    provider, (primary, fallback) = picked
    tag = provider
    if provider == "gemini":
        tag += ":" + str(settings(engine).get("geminiModel") or GEMINI_MODEL)
    else:
        try:
            tag += ":" + runtime.model_for("mt").id
        except Exception:
            log.debug("no local MT model id for the cache key", exc_info=True)
    out: list[str] = [""] * len(lines)
    info: dict[str, Any] = {"provider": provider, "fallbackWindows": 0, "errors": []}
    for start in range(0, len(lines), WINDOW):
        chunk = lines[start:start + WINDOW]
        before = [(lines[j], out[j]) for j in range(max(0, start - BEFORE), start)]
        after = lines[start + len(chunk):start + len(chunk) + AFTER]
        ref_chunk = refs[start:start + len(chunk)] if refs is not None else None
        extra: dict[str, Any] = {"refs": ref_chunk, "ref_lang": ref_lang} if ref_chunk is not None else {}
        key = ("lines", tag, src, tgt, title, chunk, before, after, *((ref_lang, ref_chunk) if extra else ()))
        cached = cache_get(_ck(key))
        res: list[str] | None = cached if isinstance(cached, list) and len(cached) == len(chunk) else None
        if res is None:
            try:
                res = primary(chunk, src, tgt, before=before, after=after, title=title, **extra)
            except Exception as e:  # noqa: BLE001
                info["errors"].append(str(e))
                log.warning("translator %s failed: %s", provider, e)
                info["fallbackWindows"] += 1
                if fallback is not None:
                    res = fallback(chunk, src, tgt, before=before, after=after, title=title, **extra)
                else:
                    res = runtime.translate(chunk, src, tgt)  # sentence MT, line by line (no context)
            else:
                cache_put(_ck(key), res)
        out[start:start + len(chunk)] = res
        if on_window:
            on_window(start, res)
    return out, info


def _ck(parts: Any) -> str:
    import hashlib

    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
