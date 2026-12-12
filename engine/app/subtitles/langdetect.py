"""Language detection (lingua, local, restricted to the supported languages)."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from app.contracts import Cue

SUPPORTED = ("ja", "ko", "zh", "vi", "de", "ru", "en")
_HANGUL = re.compile(r"[가-힯ᄀ-ᇿ㄰-㆏]")
_KANA = re.compile(r"[぀-ヿㇰ-ㇿ]")
_HAN = re.compile(r"[一-鿿]")


@lru_cache(maxsize=1)
def _detector() -> Any:
    from lingua import Language, LanguageDetectorBuilder

    langs = [
        Language.JAPANESE, Language.KOREAN, Language.CHINESE, Language.VIETNAMESE,
        Language.GERMAN, Language.RUSSIAN, Language.ENGLISH,
    ]
    return LanguageDetectorBuilder.from_languages(*langs).with_preloaded_language_models().build()


def detect_text(text: str) -> tuple[str, float]:
    """Return (lang code or 'und', confidence 0..1)."""
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 3:
        return "und", 0.0
    n = len(letters)
    hangul = len(_HANGUL.findall(text))
    kana = len(_KANA.findall(text))
    han = len(_HAN.findall(text))
    if hangul / n > 0.2:
        return "ko", min(1.0, hangul / n + 0.2)
    if kana / n > 0.1:
        return "ja", min(1.0, kana / n * 3 + 0.3)
    if han / n > 0.5:
        return "zh", min(1.0, han / n)  # kana-free Han text
    from lingua import Language

    values = _detector().compute_language_confidence_values(text)
    if not values:
        return "und", 0.0
    top = values[0]
    code = {
        Language.JAPANESE: "ja", Language.KOREAN: "ko", Language.CHINESE: "zh",
        Language.VIETNAMESE: "vi", Language.GERMAN: "de", Language.RUSSIAN: "ru",
        Language.ENGLISH: "en",
    }[top.language]
    return code, float(top.value)


def detect_language(cues: list[Cue], sample: int = 300) -> tuple[str, float]:
    """Detect over an even sample of cue texts."""
    texts = [c.text for c in cues if c.text.strip()]
    if not texts:
        return "und", 0.0
    step = max(1, len(texts) // sample)
    code, conf = detect_text("\n".join(texts[::step][:sample]))
    return (code, conf) if conf >= 0.3 else ("und", conf)
