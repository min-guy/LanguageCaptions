"""translation routes: which translator subtitles use, and the Gemini API key (stored, never returned)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.ai import translators
from app.api.common import ERRORS, get_ctx

router = APIRouter(tags=["translation"])


class TranslationStatus(BaseModel):
    provider: str
    geminiModel: str
    hasGeminiKey: bool
    localContext: bool  # the selected local MT model translates line by line with context
    offline: bool


class GeminiKeyBody(BaseModel):
    key: str | None = None


class GeminiTest(BaseModel):
    ok: bool
    sample: str | None = None
    model: str | None = None  # the model that answered (a backup when the chosen one was busy)
    error: str | None = None


def _status(request: Request) -> TranslationStatus:
    from app.ai.state import bind_engine, offline_mode

    ctx = get_ctx(request)
    bind_engine(ctx)
    s = translators.settings(ctx)
    return TranslationStatus(
        provider=str(s.get("provider") or "local"), geminiModel=str(s.get("geminiModel") or translators.GEMINI_MODEL),
        hasGeminiKey=translators.gemini_key() is not None, localContext=translators.local_available(),
        offline=offline_mode())


@router.get("/translation", response_model=TranslationStatus, responses=ERRORS)
def get_translation(request: Request) -> TranslationStatus:
    return _status(request)


@router.put("/translation/gemini-key", response_model=TranslationStatus, responses=ERRORS)
def put_gemini_key(body: GeminiKeyBody, request: Request) -> TranslationStatus:
    """Store the key (empty or null removes it). The key is never sent back."""
    translators.set_gemini_key((body.key or "").strip() or None)
    return _status(request)


@router.post("/translation/gemini-test", response_model=GeminiTest, responses=ERRORS)
def test_gemini(request: Request) -> GeminiTest:
    """Translate one short line with the stored key, to check key, model and connection."""
    ctx = get_ctx(request)
    key = translators.gemini_key()
    if not key:
        return GeminiTest(ok=False, error="No Gemini API key saved")
    model = str(translators.settings(ctx).get("geminiModel") or translators.GEMINI_MODEL)
    try:
        out, used = translators.gemini_call(["안녕하세요, 만나서 반가워요."], "ko", "en", before=[], after=[],
                                            title=None, key=key, model=model)
    except translators.TranslatorError as e:
        return GeminiTest(ok=False, error=str(e))
    return GeminiTest(ok=True, sample=out[0], model=used)
