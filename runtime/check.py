"""Проверка содержимого готового образа до его запуска."""

import hashlib
import importlib.metadata
import json
from pathlib import Path

import piper
import wyoming_piper


def main():
    model = json.loads(Path(__file__).with_name("manifest.json").read_bytes())
    for key, version in model["engine"].items():
        if importlib.metadata.version(key) != version:
            raise ValueError(f"Неверная версия {key}")
    for name, info in model["files"].items():
        if name.startswith("voice/"):
            file = Path("/") / name
        elif name.startswith("espeak-ng-data/"):
            file = Path(piper.__file__).parent / name
        else:
            continue
        with file.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != info["sha256"]:
                raise ValueError(f"Ошибка проверки SHA-256: {file}")
    if json.loads(Path(wyoming_piper.__file__).with_name("voices.json").read_bytes()) != {}:
        raise ValueError("Каталог внешних голосов должен быть пуст")
    import stress_fix_ru

    stress_fix_ru.install()
    from silero_stress import load_accentor

    if "д+ома" not in load_accentor()("Все уже дома."):
        raise ValueError("Не работает расстановка ударений")


if __name__ == "__main__":
    main()
