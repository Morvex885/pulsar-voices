#!/usr/bin/env python3
"""Список фраз для записи: открытые русские предложения и шаблоны голосового ассистента."""

from __future__ import annotations

import argparse
import bz2
import random
import re
import sys
from collections.abc import Iterator
from pathlib import Path

from num2words import num2words
from units_ru import _form

REPO = Path(__file__).resolve().parent.parent

CYRILLIC_ONLY = re.compile(r"^[А-ЯЁа-яё0-9 ,.!?;:—–\-«»\"()']+$")


def plural(n: int, forms: tuple[str, str, str]) -> str:
    return _form(str(n), forms)


def eval_texts() -> set[str]:
    texts = set()
    for name in ("phrases.txt", "homographs_gold.tsv", "homographs_rules_holdout.tsv"):
        for line in (REPO / "evaluation" / name).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                texts.add(norm(line.split("\t", 1)[0]))
    return texts


def norm(text: str) -> str:
    text = text.lower().replace("ё", "е").replace("+", "").replace("\u0301", "")
    return re.sub(r"[^а-я0-9]+", " ", text).strip()


def _external_lines(path: Path) -> Iterator[str]:
    if path.suffix == ".bz2":  # Выгрузка Tatoeba: идентификатор, язык, текст.
        with bz2.open(path, "rt", encoding="utf-8") as file:
            yield from (line.rsplit("\t", 1)[-1] for line in file)
    else:
        with path.open(encoding="utf-8-sig") as file:
            yield from file


def external(
    path: Path,
    n: int,
    rng: random.Random,
    exclude: set[str],
    endings: str = ".!?",
    min_chars: int = 30,
) -> list[str]:
    seen, pool = set(), []
    for line in _external_lines(path):
        text = line.strip()
        key = norm(text)
        words = key.split()
        if (
            not min_chars <= len(text) <= 160
            or not CYRILLIC_ONLY.match(text)
            or text[-1] not in endings
            or not words
            or sum(map(len, words)) / len(words) > 7.0
            or key in seen
            or key in exclude
        ):
            continue
        seen.add(key)
        pool.append(text)
    pool.sort()
    rng.shuffle(pool)
    return pool[:n]


ROOMS = [
    "в гостиной",
    "в спальне",
    "на кухне",
    "в детской",
    "в коридоре",
    "в ванной",
    "в кабинете",
    "на балконе",
]
DEVICES_ON = [
    "свет",
    "кондиционер",
    "обогреватель",
    "увлажнитель",
    "очиститель воздуха",
    "телевизор",
    "робот-пылесос",
]
MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
WEEKDAYS = [
    "в понедельник",
    "во вторник",
    "в среду",
    "в четверг",
    "в пятницу",
    "в субботу",
    "в воскресенье",
]
WEATHER = [
    "ясно",
    "пасмурно",
    "небольшой дождь",
    "мокрый снег",
    "туман",
    "переменная облачность",
    "гроза",
    "снегопад",
    "солнечно",
]
NAMES = ["другом", "мамой", "соседкой", "бабушкой", "мастером", "врачом", "коллегами"]
FIXED = [
    "Готово!",
    "Сделано.",
    "Хорошо, включаю.",
    "Не поняла, повтори, пожалуйста.",
    "Извини, я не могу это сделать.",
    "Сейчас посмотрю.",
    "Секунду, уточняю.",
    "Конечно!",
    "Не нашла такого устройства в умном доме.",
    "Устройство не отвечает, проверь, включено ли оно в сеть.",
    "Музыка на паузе.",
    "Продолжаю воспроизведение.",
    "Ставлю следующий трек.",
    "Громкость семь.",
    "Ты точно хочешь выключить весь свет?",
    "Напомнить ещё раз через десять минут?",
    "Кажется, дверь на балконе открыта.",
    "Входная дверь заперта.",
    "Датчик протечки сработал на кухне!",
    "Пора ложиться спать, уже поздно.",
    "Доброй ночи! Выключаю свет во всех комнатах.",
    "Доброе утро! Пора вставать.",
    "С возвращением домой!",
    "Пока! Включаю режим охраны.",
    "Звонок в дверь.",
    "Курьер у входа.",
    "Стиральная машина закончила работу.",
    "Посудомойка завершила цикл, можно доставать посуду.",
    "Батарейка в датчике движения почти села.",
    "Робот-пылесос застрял под диваном.",
    "Уровень углекислого газа высокий, стоит проветрить комнату.",
    "Влажность в детской слишком низкая, включаю увлажнитель.",
    "Я здесь. Чем помочь?",
    "Интересный вопрос! Давай разберёмся.",
    "Вот что мне удалось найти.",
    "Если коротко: да, так можно, но есть пара нюансов.",
    "Не уверена, но, кажется, это так.",
]


def assistant(rng: random.Random) -> list[str]:
    out = list(FIXED)
    for room in ROOMS:
        for dev in DEVICES_ON:
            out.append(rng.choice(["Включаю", "Выключаю"]) + f" {dev} {room}.")
        t = rng.randint(17, 27)
        out.append(f"Температура {room} {t} °C, влажность {rng.randint(25, 65)} %.")
    for t in list(range(-25, 36, 3)) + [-1, 1, 2, 11, 21, 22]:
        out.append(f"Сейчас на улице {t:+d} °C, {rng.choice(WEATHER)}.")
        out.append(f"Завтра днём {t:+d} °C, ветер {rng.randint(1, 15)} м/с.")
    # Женский род и нужный падеж вместо чтения цифр в мужском роде.
    for n in [1, 2, 3, 4, 5, 7, 10, 12, 15, 20, 21, 22, 25, 30, 40, 45, 90]:
        acc = num2words(n, lang="ru", gender="f", case="a", animate=False)
        nom = num2words(n, lang="ru", gender="f", case="n")
        out.append(f"Ставлю таймер на {acc} {plural(n, ('минуту', 'минуты', 'минут'))}.")
        out.append(f"Осталось {nom} {plural(n, ('минута', 'минуты', 'минут'))}.")
    for h, m in [
        (6, 30),
        (7, 0),
        (7, 15),
        (7, 45),
        (8, 10),
        (9, 0),
        (12, 30),
        (14, 5),
        (18, 20),
        (21, 0),
        (22, 45),
        (23, 59),
        (0, 15),
    ]:
        out.append(f"Будильник установлен на {h}:{m:02d}.")
        out.append(f"Сейчас {h}:{m:02d}.")
    for r in [72, 81, 89, 90, 91, 92, 95, 100, 101, 104]:
        k = rng.randint(1, 99)
        cur = rng.choice([("Доллар", "Курс доллара"), ("Евро", "Курс евро"), ("Юань", "Курс юаня")])
        out.append(
            f"{cur[0]} сегодня стоит {r} {plural(r, ('рубль', 'рубля', 'рублей'))} "
            f"{num2words(k, lang='ru', gender='f', case='a', animate=False)} "
            f"{plural(k, ('копейку', 'копейки', 'копеек'))}."
        )
        out.append(f"{cur[1]} вырос на {rng.randint(1, 3)},{rng.randint(1, 9)} %.")
    for d in [1, 2, 3, 8, 13, 15, 21, 23, 30, 31]:
        out.append(f"Напоминаю: {d} {rng.choice(MONTHS)} встреча с {rng.choice(NAMES)}.")
    for wd in WEEKDAYS:
        out.append(
            f"{wd.capitalize()} обещают {rng.choice(WEATHER)}, днём {rng.randint(-10, 25):+d} °C."
        )
    for p in [741, 745, 750, 755, 760, 768]:
        out.append(
            f"Атмосферное давление {p} мм рт. ст., это {'выше' if p > 750 else 'ниже'} нормы."
        )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--sentences", type=Path, help="Common Voice *.txt или Tatoeba *.tsv.bz2")
    ap.add_argument("--out", type=Path, required=True, help="Новый файл")
    ap.add_argument("--sentences-n", type=int, default=1400)
    ap.add_argument(
        "--exclude", type=Path, action="append", default=[], help="Исключить фразы из файла"
    )
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--endings", default=".!?", help="Допустимые последние символы внешних фраз")
    ap.add_argument("--min-chars", type=int, default=30)
    ap.add_argument("--no-templates", action="store_true", help="Только внешние фразы")
    a = ap.parse_args()
    if a.sentences_n < 0 or not 1 <= a.min_chars <= 160 or not a.endings:
        ap.error("Нужно: --sentences-n >= 0, --min-chars от 1 до 160, непустое --endings")
    if a.no_templates and not a.sentences:
        ap.error("--no-templates требует --sentences")

    rng = random.Random(a.seed)
    exclude = eval_texts()
    for path in a.exclude:
        exclude.update(
            norm(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()
        )
    phrases = []
    if not a.no_templates:
        for phrase in assistant(rng):
            key = norm(phrase)
            if key not in exclude:
                phrases.append(phrase)
                exclude.add(key)
    if a.sentences:
        phrases.extend(external(a.sentences, a.sentences_n, rng, exclude, a.endings, a.min_chars))
    rng.shuffle(phrases)
    with a.out.open("x", encoding="utf-8") as file:
        file.writelines(f"{phrase}\n" for phrase in phrases)
    print(f"Фраз: {len(phrases)} → {a.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
