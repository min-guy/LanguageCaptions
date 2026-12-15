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
        return recognize(self._engine, base64.b64decode(job["image_b64"]), job.get("lang"))

    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability:
        return base_availability(spec, hw, installed=True)


NO_SPACE = ("ja", "zh")


def recognize(engine: Any, image: bytes, lang: str | None = None, line_reader: Any = None) -> list[dict[str, Any]]:
    """OCR one image: confident text lines in reading order. Subtitles are never upside down, so the angle
    classifier stays off (it flipped upright Korean lines and read them as nonsense). Words the detector boxed
    separately are joined into their row, left to right. `line_reader` (e.g. VietOCR) reads each detected box
    instead of the RapidOCR recognizer."""
    if line_reader is None:
        result, _ = engine(image, use_cls=False)
        found = [(box, str(t), float(s)) for box, t, s in (result or [])]
    else:
        import io

        from PIL import Image

        boxes, _ = engine(image, use_cls=False, use_rec=False)
        img = Image.open(io.BytesIO(image)).convert("RGB")
        found = []
        for box in boxes if boxes is not None else []:
            xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
            pad = max(2.0, (max(ys) - min(ys)) * 0.1)
            # padded above and below only: sideways padding catches a letter of the next word
            crop = img.crop((max(0, min(xs)), max(0, min(ys) - pad), min(img.width, max(xs)),
                             min(img.height, max(ys) + pad)))
            text, score = line_reader(crop)
            found.append((box, text, score))
    words = [{"text": t.strip(), "score": s, "box": [[float(x), float(y)] for x, y in box]}
             for box, t, s in found if s >= 0.6 and t.strip()]
    return _rows(words, "" if lang in NO_SPACE else " ")


def _drop_overlaps(row: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A box mostly inside its neighbour is the same text read twice ("i ich"): keep the longer reading."""
    def span(w: dict[str, Any]) -> tuple[float, float]:
        xs = [p[0] for p in w["box"]]
        return min(xs), max(xs)

    kept: list[dict[str, Any]] = []
    for w in row:
        if kept:
            (a0, a1), (b0, b1) = span(kept[-1]), span(w)
            overlap = min(a1, b1) - max(a0, b0)
            if overlap > 0.5 * min(a1 - a0, b1 - b0):
                if len(w["text"]) > len(kept[-1]["text"]):
                    kept[-1] = w
                continue
            if overlap > 0:  # boxes touching: a cut-off letter at the edge repeats ("sein, i" + "ich")
                head, _, last = kept[-1]["text"].rpartition(" ")
                if head and last and w["text"].startswith(last):
                    kept[-1] = {**kept[-1], "text": head}
        kept.append(w)
    return kept


def _rows(words: list[dict[str, Any]], sep: str) -> list[dict[str, Any]]:
    """Group boxes into rows (vertical centres within half a line height), each read left to right."""
    def mid(w: dict[str, Any]) -> float:
        return sum(p[1] for p in w["box"]) / 4

    def height(w: dict[str, Any]) -> float:
        return max(p[1] for p in w["box"]) - min(p[1] for p in w["box"])

    rows: list[list[dict[str, Any]]] = []
    for w in sorted(words, key=mid):
        if rows and abs(mid(w) - sum(mid(x) for x in rows[-1]) / len(rows[-1])) <= max(height(w), 1) / 2:
            rows[-1].append(w)
        else:
            rows.append([w])
    out = []
    for row in rows:
        row.sort(key=lambda w: min(p[0] for p in w["box"]))
        row = _drop_overlaps(row)
        xs = [p[0] for w in row for p in w["box"]]
        ys = [p[1] for w in row for p in w["box"]]
        out.append({"text": sep.join(w["text"] for w in row), "score": min(w["score"] for w in row),
                    "box": [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]]})
    return out


def create() -> RapidOcrBackend:
    return RapidOcrBackend()
