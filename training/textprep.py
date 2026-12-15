"""Общая с сервером русская нормализация и разметка ударений, формы для сравнения ASR."""

from __future__ import annotations

import functools
import re
import unicodedata

_LATIN = re.compile(r"[a-zA-Z]")
STRESS = "\u0301"


@functools.cache
def _chain():
    import latin_ru
    import stress_fix_ru
    import units_ru

    units_ru.install()
    stress_fix_ru.install()
    latin_ru.install()
    from silero_stress import load_accentor
    from wyoming_piper.english_normalizer import EnglishNormalizer
    from wyoming_piper.handler import preprocess_text_for_stress
    from wyoming_piper.russian_normalizer import RussianNormalizer

    return (
        EnglishNormalizer(),
        RussianNormalizer(use_yo=True),
        preprocess_text_for_stress,
        load_accentor(),
    )


def accentor():
    """Общий акцентор с поправками; исходный Silero доступен через `.accentor`."""
    return _chain()[3]


def normalize(text: str) -> str:
    """Нормализаторы форка: английский при наличии латиницы, затем русский с ё."""
    eng, rus, _, _ = _chain()
    if _LATIN.search(text):
        text = eng.normalize(text)
    return rus.normalize(text)


def prepare_text(text: str) -> str:
    """Как на сервере: нормализация и расстановка U+0301 после ударных гласных."""
    _, _, stress, acc = _chain()
    return stress(normalize(text), acc)


def cer_normalize(text: str) -> str:
    """Форма для CER: нижний регистр, ё→е, без ударений и пунктуации."""
    text = unicodedata.normalize("NFC", text.replace("+", "").replace(STRESS, ""))
    text = text.lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]|_", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_CLOCK = re.compile(r"\b(\d{1,2})[.:](\d{2})\b")
# Whisper иногда склеивает время («на 2100»), но «в 2026 году» — не время.
_GLUED_CLOCK = re.compile(r"(?i)\b(на|сейчас)\s+([01]?\d|2[0-3])([0-5]\d)\b(?!\s*год)")


def _clock_words(h: int, mm: str) -> str:
    from num2words import num2words

    minutes = (
        ("ноль " + num2words(int(mm[1]), lang="ru"))
        if mm[0] == "0"
        else num2words(int(mm), lang="ru")
    )
    return f"{num2words(h, lang='ru')} {minutes}"


def _spell_clock(text: str) -> str:
    return _CLOCK.sub(lambda m: _clock_words(int(m.group(1)), m.group(2)), text)


def spell_digits(text: str, pad: bool = False) -> str:
    """Время и оставшиеся числа — словами. `pad` разделяет слитные «7часов»."""
    from num2words import num2words

    sep = " " if pad else ""
    return re.sub(
        r"\d+", lambda m: sep + num2words(int(m.group()), lang="ru") + sep, _spell_clock(text)
    )


def asr_normalize(text: str) -> str:
    """Для сравнения с ASR: время, серверная нормализация, затем оставшиеся числа."""
    if re.search(r"\d", text):
        text = _GLUED_CLOCK.sub(
            lambda m: f"{m.group(1)} {_clock_words(int(m.group(2)), m.group(3))}", text
        )
    if re.search(r"[\dA-Za-z]", text):
        text = spell_digits(normalize(_spell_clock(text)), pad=True)
    return cer_normalize(text)
