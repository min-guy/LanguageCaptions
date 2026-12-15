"""VietOCR (vgg_transformer, ONNX export) text-line recognizer for Vietnamese: the PP-OCR Latin recognizer has no
Vietnamese letters, so tone marks were lost. Lines are found by RapidOCR's detector, then each line image is read
here: encoder once, then the decoder one character at a time (greedy)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

GO, END, FIRST_CHAR = 1, 2, 4
MAX_CHARS = 128


class VietOcr:
    def __init__(self, folder: Path) -> None:
        import onnxruntime as ort  # type: ignore[import-untyped]

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        self.enc = ort.InferenceSession(str(folder / "encoder.onnx"), opts, providers=["CPUExecutionProvider"])
        self.dec = ort.InferenceSession(str(folder / "decoder.onnx"), opts, providers=["CPUExecutionProvider"])
        self.vocab: str = json.loads((folder / "vocab.json").read_text(encoding="utf-8"))

    def __call__(self, line: Any) -> tuple[str, float]:
        """(text, confidence 0..1) of one cropped text line (PIL image)."""
        import numpy as np

        w, h = line.size
        width = max(32, min(512, math.ceil(32 * w / max(1, h) / 10) * 10))
        x = np.asarray(line.convert("RGB").resize((width, 32)), dtype=np.float32) / 255.0
        memory = self.enc.run(None, {"img": x.transpose(2, 0, 1)[None]})[0]
        tokens, probs = [GO], []
        for _ in range(MAX_CHARS):
            logits = self.dec.run(None, {"tgt": np.array(tokens, dtype=np.int64)[:, None], "memory": memory})[0][0]
            p = np.exp(logits - logits.max())
            p /= p.sum()
            t = int(p.argmax())
            if t == END:
                break
            tokens.append(t)
            probs.append(float(p[t]))
        text = "".join(self.vocab[t - FIRST_CHAR] for t in tokens[1:] if FIRST_CHAR <= t < FIRST_CHAR + len(self.vocab))
        return text, (sum(probs) / len(probs)) if probs else 0.0
