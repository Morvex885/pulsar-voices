#!/usr/bin/env python3
"""Подготовка локальных подписанных клипов для русской модели Piper medium."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import multiprocessing
import re
import statistics
import sys
import time
import warnings
from collections import defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from training.textprep import STRESS, asr_normalize, prepare_text

SR = 22050
AUDIO_EXTS = (".wav", ".flac", ".ogg", ".opus", ".mp3")
MIN_SEC, MAX_SEC = 0.8, 15.0
HELDOUT_MIN_SEC, HELDOUT_MAX_SEC = 2.0, 10.0
RATE_K = 3.0
MIN_HOURS, MAX_REJECT_SHARE = 1.0, 0.30
_SIL = re.compile(r"sil\s*<\[\s*\d*\s*\]>", re.IGNORECASE)


@dataclass
class Item:
    id: str
    audio: Path | None
    text: str
    clean: str = ""
    prepared: str = ""
    ref: str = ""
    duration: float = 0.0
    cer: float | None = None
    reject: str = ""
    detail: str = ""

    @property
    def filename(self) -> str:
        return f"{self.id}.wav"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def _stem(name: str) -> str:
    folded = name.lower()
    for ext in AUDIO_EXTS:
        if folded.endswith(ext):
            return name[: -len(ext)]
    return name


def _find_audio(raw: Path, name: str) -> Path | None:
    stem = _stem(name)
    for directory in (raw / "wavs", raw / "wav", raw):
        path = directory / name
        if path.is_file():
            return path
        for ext in AUDIO_EXTS:
            path = directory / f"{stem}{ext}"
            if path.is_file():
                return path
    return None


def _load_ljspeech(raw: Path, literal: bool) -> Iterator[Item]:
    with (raw / "metadata.csv").open(encoding="utf-8-sig", newline="") as file:
        quoting = csv.QUOTE_NONE if literal else csv.QUOTE_MINIMAL
        for row in csv.reader(file, delimiter="|", quoting=quoting):
            if not row or not (name := row[0].strip()):
                continue
            columns = row[1:3]
            text = next((col for col in reversed(columns) if col.strip()), "")
            yield Item(Path(_stem(name)).name, _find_audio(raw, name), text)


def _load_jsonl(files: Iterable[Path]) -> Iterator[Item]:
    for path in files:
        with path.open(encoding="utf-8-sig") as file:
            for i, line in enumerate(file, 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    audio = obj.get("audio") or obj.get("path")
                    source = path.parent / audio if audio else None
                    name = str(obj.get("id") or (source.name if source else ""))
                    text = obj.get("text") or ""
                    if not isinstance(text, str):
                        raise TypeError("поле text должно быть строкой")
                except (AttributeError, TypeError, ValueError) as err:
                    raise ValueError(f"{path}:{i}: {err}") from err
                yield Item(
                    Path(_stem(name)).name, source if source and source.is_file() else None, text
                )


def load_raw(raw: Path, literal_csv: bool) -> tuple[str, list[Item]]:
    if (raw / "metadata.csv").is_file():
        return "ljspeech", list(_load_ljspeech(raw, literal_csv))
    files = sorted(raw.glob("*.jsonl"))
    if files:
        return "jsonl", list(_load_jsonl(files))
    raise SystemExit(f"Нет metadata.csv или *.jsonl в {raw}")


def clean_markup(text: str) -> str:
    """Удаляет sil<[N]>, звёздочки и разделители, сохраняя ручные ударения `+`."""
    return " ".join(_SIL.sub(" ", text).replace("*", "").replace("|", " ").split())


def _convert(src: Path, dst: Path) -> tuple[float, str, str]:
    import librosa
    import numpy as np
    import soundfile as sf
    from audioread import DecodeError

    try:
        with warnings.catch_warnings():
            # librosa сначала пробует libsndfile, затем audioread.
            warnings.simplefilter("ignore", category=FutureWarning)
            warnings.filterwarnings("ignore", message="PySoundFile failed.*")
            audio, _ = librosa.load(src, sr=SR, mono=True)
    except (DecodeError, OSError, EOFError, ValueError, sf.LibsndfileError) as err:
        return 0.0, "undecodable", f"{type(err).__name__}: {err}"[:200]
    if audio.size == 0 or not np.isfinite(audio).all():
        return 0.0, "undecodable", "Пустое аудио или недопустимые отсчёты"
    duration = audio.size / SR
    if duration < MIN_SEC:
        return duration, "too_short", f"{duration:.2f}s"
    if duration > MAX_SEC:
        return duration, "too_long", f"{duration:.2f}s"
    sf.write(dst, np.clip(audio, -1.0, 1.0, out=audio), SR, subtype="PCM_16")
    return duration, "", ""


def prepare_items(items: list[Item]) -> None:
    seen: set[str] = set()
    for n, item in enumerate(items, 1):
        if item.id in ("", ".", "..") or any(char in item.id for char in "\r\n\0"):
            item.reject = "bad_id"
        elif item.id in seen:
            item.reject = "duplicate_id"
        elif item.audio is None:
            item.reject = "missing"
        seen.add(item.id)
        if item.reject:
            continue
        item.clean = clean_markup(item.text)
        if item.clean:
            item.prepared = prepare_text(item.clean)
            item.ref = asr_normalize(item.prepared)
        if not item.ref:
            item.reject = "empty_text"
        if n % 500 == 0:
            log(f"Текст {n}/{len(items)}")


def convert_audio(items: list[Item], wav_dir: Path, workers: int) -> None:
    todo = [item for item in items if not item.reject]
    log(f"Конвертация {len(todo)} клипов, процессов: {workers}")
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        results = pool.map(
            _convert,
            (item.audio for item in todo),
            (wav_dir / item.filename for item in todo),
            chunksize=8,
        )
        for n, (item, result) in enumerate(zip(todo, results, strict=True), 1):
            item.duration, item.reject, item.detail = result
            if n % 500 == 0:
                log(f"Аудио {n}/{len(todo)}")


def filter_asr(items: list[Item], wav_dir: Path, batch_size: int, max_cer: float) -> None:
    from evaluation.asr import cer, transcribe

    todo = [item for item in items if not item.reject]
    if not todo:
        return
    chunk = batch_size * 16
    started = time.perf_counter()
    log(f"Whisper: {len(todo)} клипов, размер пакета {batch_size}")
    for offset in range(0, len(todo), chunk):
        part = todo[offset : offset + chunk]
        hypotheses = transcribe([str(wav_dir / item.filename) for item in part], batch_size)
        for item, hyp in zip(part, hypotheses, strict=True):
            item.cer = cer(item.ref, asr_normalize(hyp))
            if item.cer > max_cer:
                item.reject, item.detail = "cer", f"{item.cer:.3f}: {hyp}"
        done = offset + len(part)
        elapsed = time.perf_counter() - started
        log(
            f"Whisper {done}/{len(todo)}, {elapsed:.0f} с, осталось около {elapsed / done * (len(todo) - done):.0f} с"
        )


def filter_rate(items: list[Item]) -> dict[str, float]:
    todo = [item for item in items if not item.reject]
    if not todo:
        return {}
    rates = [len(item.ref) / item.duration for item in todo]
    med = statistics.median(rates)
    mad = statistics.median(abs(rate - med) for rate in rates) * 1.4826
    lo, hi = med - RATE_K * mad, med + RATE_K * mad
    for item, rate in zip(todo, rates, strict=True):
        if not lo <= rate <= hi:
            item.reject, item.detail = "rate_outlier", f"{rate:.1f} chars/s"
    return {"median": med, "mad_scaled": mad, "low": lo, "high": hi}


def split_heldout(kept: list[Item], count: int, path: Path | None) -> tuple[list[Item], list[Item]]:
    if path:
        with path.open(encoding="utf-8-sig", newline="") as file:
            frozen = {row[0].removesuffix(".wav") for row in csv.reader(file, delimiter="|") if row}
        heldout = [item for item in kept if item.id in frozen]
        if len(heldout) != len(frozen):
            log(
                f"Внимание: отсутствующих или отсеянных ID из heldout: {len(frozen) - len(heldout)}"
            )
    else:
        candidates = [item for item in kept if HELDOUT_MIN_SEC <= item.duration <= HELDOUT_MAX_SEC]
        candidates.sort(key=lambda item: hashlib.sha1(item.id.encode()).digest())
        heldout = candidates[:count]
    held_ids = {item.id for item in heldout}
    return [item for item in kept if item.id not in held_ids], heldout


def write_csv(path: Path, rows: Iterable[Iterable[str]]) -> None:
    with path.open("x", encoding="utf-8", newline="") as file:
        csv.writer(file, delimiter="|", lineterminator="\n").writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True, help="Новый каталог")
    ap.add_argument("--heldout", type=int, default=20)
    ap.add_argument("--heldout-from", type=Path, help="Сохранить ID из прежнего heldout.csv")
    ap.add_argument("--max-cer", type=float, default=0.10)
    ap.add_argument("--asr-batch", type=int, default=8)
    ap.add_argument("--skip-asr", action="store_true", help="Не проверять подписи независимым ASR")
    ap.add_argument("--jobs", type=int, default=8, help="Число процессов конвертации")
    ap.add_argument(
        "--literal-csv", action="store_true", help="Не считать кавычки служебными в исходном CSV"
    )
    args = ap.parse_args()
    if args.heldout < 0 or args.jobs < 1 or args.asr_batch < 1 or not 0 <= args.max_cer <= 1:
        ap.error("Нужно: --heldout >= 0, --jobs и --asr-batch >= 1, --max-cer от 0 до 1")
    if args.heldout_from and not args.heldout_from.is_file():
        ap.error("Файл --heldout-from не найден")

    import numpy as np
    import torch

    fmt, items = load_raw(args.raw, args.literal_csv)
    log(f"{args.raw}: формат {fmt}, строк: {len(items)}")
    try:
        args.out.mkdir(parents=True)
    except FileExistsError:
        ap.error(f"Каталог вывода уже существует: {args.out}")
    wav_dir = args.out / "wav"
    wav_dir.mkdir()

    torch.manual_seed(0)
    np.random.seed(0)
    prepare_items(items)
    convert_audio(items, wav_dir, args.jobs)
    if not args.skip_asr:
        filter_asr(items, wav_dir, args.asr_batch, args.max_cer)
    rate_stats = filter_rate(items)
    kept = [item for item in items if not item.reject]
    train, heldout = split_heldout(kept, args.heldout, args.heldout_from)
    rejected = [item for item in items if item.reject]

    write_csv(args.out / "metadata.csv", ((item.filename, item.prepared) for item in train))
    write_csv(
        args.out / "heldout.csv", ((item.filename, item.prepared, item.clean) for item in heldout)
    )
    write_csv(args.out / "rejected.csv", ((item.id, item.reject, item.detail) for item in rejected))

    by_reason: dict[str, list[str]] = defaultdict(list)
    for item in rejected:
        by_reason[item.reject].append(item.id)
        # Эти файлы созданы только текущим запуском в новом каталоге.
        if item.reject in ("cer", "rate_outlier"):
            (wav_dir / item.filename).unlink()

    cers = [item.cer for item in items if item.cer is not None]
    kept_cers = [item.cer for item in kept if item.cer is not None]
    hours = sum(item.duration for item in train) / 3600
    share = len(rejected) / len(items) if items else 1.0
    report = {
        "raw": str(args.raw),
        "format": fmt,
        "input": len(items),
        "kept": len(kept),
        "train": len(train),
        "heldout": len(heldout),
        "rejected": len(rejected),
        "rejected_share": round(share, 4),
        "rejections": {
            reason: {"count": len(ids), "examples": ids[:10]} for reason, ids in by_reason.items()
        },
        "hours": round(hours, 4),
        "heldout_hours": round(sum(item.duration for item in heldout) / 3600, 4),
        "mean_utt_sec": round(statistics.fmean(item.duration for item in train), 3)
        if train
        else 0.0,
        "with_stress_marks": sum(STRESS in item.prepared for item in train),
        "cer": {
            "max_allowed": None if args.skip_asr else args.max_cer,
            "evaluated": len(cers),
            "mean_all": round(statistics.fmean(cers), 4) if cers else None,
            "mean_kept": round(statistics.fmean(kept_cers), 4) if kept_cers else None,
            "median_all": round(statistics.median(cers), 4) if cers else None,
            "p90_all": round(float(np.percentile(cers, 90)), 4) if cers else None,
            "max_all": round(max(cers), 4) if cers else None,
        },
        "speaking_rate_chars_per_sec": {key: round(value, 3) for key, value in rate_stats.items()},
        "filters": {
            "duration_sec": [MIN_SEC, MAX_SEC],
            "rate_mad_k": RATE_K,
            "heldout_duration_sec": [HELDOUT_MIN_SEC, HELDOUT_MAX_SEC],
        },
    }
    with (args.out / "report.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    log(
        f"Обучение: {len(train)} ({hours:.2f} ч); heldout: {len(heldout)}; отсев: {len(rejected)} → {args.out}"
    )
    problems = []
    if hours < MIN_HOURS:
        problems.append(f"речи для обучения {hours:.2f} ч < {MIN_HOURS} ч")
    if share > MAX_REJECT_SHARE:
        problems.append(f"отсеяно {share:.0%} > {MAX_REJECT_SHARE:.0%}")
    if problems:
        log(f"СТОП: {'; '.join(problems)}. См. report.json и rejected.csv.")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
