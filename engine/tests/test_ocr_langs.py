"""OCR picks the text recognizer by subtitle language and fetches a missing one in the background."""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

import pytest

from app.ai import runtime
from app.ai.registry import get_registry


def _install(models: Path, model_id: str) -> None:
    item = get_registry().get(model_id)
    assert item is not None
    d = models / item.dir
    d.mkdir(parents=True, exist_ok=True)
    for f in item.files:
        (d / f.name).write_bytes(b"x")


def test_recognizer_is_chosen_by_language(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLA_MODELS_DIR", str(tmp_path))
    assert runtime.ocr_model_for("ko") is None
    assert runtime.missing_ocr_model("ko") == "ocr-ppocrv5-korean"
    assert runtime.missing_ocr_model("ru") == "ocr-ppocrv5-eslav"
    assert runtime.missing_ocr_model("de") == "ocr-ppocrv5-latin"
    assert runtime.missing_ocr_model("ja") == "ocr-ppocrv5-cjk"
    _install(tmp_path, "ocr-ppocrv5-korean")
    item = runtime.ocr_model_for("ko")
    assert item is not None and item.id == "ocr-ppocrv5-korean" and runtime.missing_ocr_model("ko") is None

    made: list[dict[str, Any]] = []

    class Fake:
        def __init__(self, **kw: Any) -> None:
            made.append(kw)

        def __call__(self, image: bytes) -> Any:
            return [([[0, 0], [1, 0], [1, 1], [0, 1]], "그럴 리가요", 0.9)], None

    import rapidocr_onnxruntime

    monkeypatch.setattr(rapidocr_onnxruntime, "RapidOCR", Fake)
    monkeypatch.setattr(runtime, "_ocr_engines", {})
    assert runtime.ocr(b"img", "ko")[0]["text"] == "그럴 리가요"
    runtime.ocr(b"img", "zh")
    assert Path(made[0]["rec_model_path"]).parts[-2:] == ("ppocrv5-korean", "rec.onnx")
    assert Path(made[0]["rec_keys_path"]).parts[-2:] == ("ppocrv5-korean", "dict.txt") and made[1] == {}


@pytest.mark.skipif(not (Path(os.environ.get("LLA_OCR_TEST_MODELS", "/nonexistent")) / "ppocrv5-korean").is_dir(),
                    reason="set LLA_OCR_TEST_MODELS to a models folder with the PP-OCRv5 recognizers")
def test_real_recognizers_read_their_scripts(monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import Image, ImageDraw, ImageFont

    monkeypatch.setenv("LLA_MODELS_DIR", os.environ["LLA_OCR_TEST_MODELS"])
    monkeypatch.setattr(runtime, "_ocr_engines", {})
    cjk = "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc"
    for lang, text in (("ko", "그럴 리가요"), ("ja", "そんなはずないでしょう"), ("ru", "Не может быть")):
        im = Image.new("RGB", (900, 160), (30, 60, 40))
        ImageDraw.Draw(im).text((40, 50), text, font=ImageFont.truetype(cjk, 44, index=1), fill="white",
                                stroke_width=3, stroke_fill="black")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        got = "".join(x["text"] for x in runtime.ocr(buf.getvalue(), lang)).replace(" ", "")
        assert got == text.replace(" ", ""), (lang, got)
