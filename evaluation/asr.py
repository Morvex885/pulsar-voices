"""Распознавание русского текста через Whisper large-v3 для фильтрации и оценки."""

from __future__ import annotations

import functools
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

MODEL = "openai/whisper-large-v3"
SR = 16000


@functools.cache
def _pipe():
    import torch
    from transformers import pipeline

    cuda = torch.cuda.is_available()
    return pipeline(
        "automatic-speech-recognition",
        model=MODEL,
        dtype=torch.float16 if cuda else torch.float32,
        device="cuda:0" if cuda else "cpu",
    )


def load_16k(path: str) -> np.ndarray:
    import librosa

    audio, _ = librosa.load(path, sr=SR, mono=True)
    return audio


def transcribe(audios: Sequence[str | np.ndarray], batch_size: int = 8) -> list[str]:
    """Пути к файлам или моно 16 кГц → тексты в том же порядке."""
    inputs = [
        {"raw": load_16k(a) if isinstance(a, str) else a, "sampling_rate": SR} for a in audios
    ]
    out = _pipe()(
        inputs,
        batch_size=batch_size,
        generate_kwargs={"language": "russian", "task": "transcribe", "num_beams": 1},
    )
    return [o["text"].strip() for o in out]


def cer(ref: str, hyp: str) -> float:
    """Доля ошибок на уровне символов после нормализации training/textprep.py."""
    import jiwer

    if not ref:
        return 0.0 if not hyp else 1.0
    return jiwer.cer(ref, hyp)
