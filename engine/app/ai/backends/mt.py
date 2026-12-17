"""CTranslate2 NLLB machine-translation backend (4B), hosted in the AI worker process.

Job: ``{"texts": [...], "src": "ja", "tgt": "en"}`` → list of translations (same order).
"""

from __future__ import annotations

from typing import Any

from app.ai.availability import base_availability
from app.ai.backend import BaseModelBackend, Placement
from app.contracts import HardwareProfile, ModelAvailability, ModelRegistryEntry

BACKEND_NAME = "ctranslate2"

# §A12.4 M6
NLLB_CODES = {"ja": "jpn_Jpan", "ko": "kor_Hang", "zh": "zho_Hans", "zh-Hans": "zho_Hans", "zh-Hant": "zho_Hant",
              "vi": "vie_Latn", "de": "deu_Latn", "ru": "rus_Cyrl", "en": "eng_Latn"}


class NllbBackend(BaseModelBackend):
    """NLLB-200 translation through CTranslate2 + SentencePiece."""
    def __init__(self) -> None:
        super().__init__()
        self._tr: Any = None
        self._sp: Any = None

    def _load(self, spec: ModelRegistryEntry, placement: Placement) -> None:
        from app.ai.cuda_libs import preload

        preload()
        import ctranslate2
        import sentencepiece as spm

        from app.ai.registry import get_item

        item = get_item(spec.id)
        if item is None:
            raise RuntimeError(f"unknown model {spec.id}")
        gpu = placement == Placement.GPU
        compute = str(item.options.get("compute_type", "int8"))
        self._tr = ctranslate2.Translator(
            str(item.local_dir()), device="cuda" if gpu else "cpu",
            compute_type=("int8_float16" if compute == "int8" else compute) if gpu else "int8",
        )
        self._sp = spm.SentencePieceProcessor(model_file=str(item.local_dir() / "sentencepiece.bpe.model"))

    def _unload(self) -> None:
        self._tr = None
        self._sp = None

    def _run(self, job: Any) -> Any:
        src = NLLB_CODES[job["src"]]
        tgt = NLLB_CODES[job["tgt"]]
        texts = [str(t) for t in job["texts"]]
        batch = [[src, *self._sp.encode(t, out_type=str), "</s>"] for t in texts]
        results = self._tr.translate_batch(
            batch, target_prefix=[[tgt]] * len(batch), beam_size=4, max_batch_size=32,
            max_decoding_length=256, repetition_penalty=1.1,
        )
        out: list[str] = []
        for r in results:
            toks = [t for t in r.hypotheses[0] if t != tgt]
            out.append(self._sp.decode(toks).strip())
        return out

    def estimate(self, spec: ModelRegistryEntry, hw: HardwareProfile) -> ModelAvailability:
        return base_availability(spec, hw, installed=True)


def create() -> NllbBackend:
    return NllbBackend()
