"""6G: RapidOCR (ONNX Runtime, PP-OCR models bundled) — CPU by default (§A12.4 M8). Runs in the AI worker.

Job: ``{"image_b64": ..., "lang": ...}`` → ``[{"text", "score", "box": [[x,y]*4]}]`` (top-to-bottom).
"""

from __future__ import annotations

import base64
from typing import Any

from app.ai.availability import base_availability
from app.ai.backend import BaseModelBackend, Placement
from app.contracts import HardwareProfile, ModelAvailability, ModelRegistryEntry

BACKEND_NAME = "rapidocr"


class RapidOcrBackend(BaseModelBackend):
    """RapidOCR (ONNX) for burned-in subtitles; usually run in-process via runtime.ocr."""
    def __init__(self) -> None:
        super().__init__()
        self._engine: Any = None

    def _load(self, spec: ModelRegistryEntry, placement: Placement) -> None:
        from rapidocr_onnxruntime import RapidOCR

        self._engine = RapidOCR()

    def _unload(self) -> None:
        self._engine = None

    def _run(self, job: Any) -> Any:
        return recognize(self._engine, base64.b64decode(job["image_b64"]))

    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability:
        return base_availability(spec, hw, installed=True)


def recognize(engine: Any, image: bytes) -> list[dict[str, Any]]:
    """OCR one image: confident text lines sorted top-to-bottom."""
    result, _ = engine(image)
    out = [{"text": str(t), "score": float(s), "box": [[float(x), float(y)] for x, y in box]}
           for box, t, s in (result or []) if float(s) >= 0.6 and str(t).strip()]
    out.sort(key=lambda r: (r["box"][0][1], r["box"][0][0]))  # type: ignore[index]
    return out


def create() -> RapidOcrBackend:
    return RapidOcrBackend()
