#!/usr/bin/env python3
"""Нарезка локальных WAV по паузам и заготовка подписей в JSONL."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import soundfile as sf

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from training.prepare_dataset import MAX_SEC, MIN_SEC


def _levels(audio: sf.SoundFile, frame: int) -> np.ndarray:
    """СКЗ по 20-мс окнам; для стерео берём максимум энергии каналов."""
    levels = []
    for block in audio.blocks(blocksize=frame * 512, dtype="float32", always_2d=True):
        if not np.isfinite(block).all():
            raise ValueError(f"Недопустимый отсчёт в {audio.name}")
        end = len(block) // frame * frame
        np.square(block, out=block)
        if end:
            windows = block[:end].reshape(-1, frame, audio.channels)
            levels.extend(windows.mean(axis=1).max(axis=1))
        if end < len(block):
            levels.append(block[end:].mean(axis=0).max())
    return np.asarray(levels, dtype=np.float32)


def segment(
    audio: sf.SoundFile,
    min_seconds: float,
    max_seconds: float,
    pause_seconds: float,
    silence_db: float,
) -> Iterator[tuple[int, int]]:
    sr = audio.samplerate
    frame = max(1, round(0.02 * sr))
    levels = _levels(audio, frame)
    active = np.flatnonzero(levels > 10 ** (silence_db / 10))
    if not active.size:
        return
    min_samples = round(min_seconds * sr)
    max_windows = int(max_seconds * sr / frame)
    pause_windows = max(1, round(pause_seconds * sr / frame))
    pads = min(round(0.10 * sr / frame), pause_windows // 2)
    cuts = np.flatnonzero(np.diff(active) > pause_windows) + 1
    for run in np.split(active, cuts):
        start = max(0, int(run[0]) - pads)
        end = min(len(levels), int(run[-1]) + 1 + pads)
        while end - start > max_windows:
            # Если паузы нет, ищем самый тихий стык ближе к концу допустимого окна.
            # Оставляем минимум одного клипа, чтобы не выбросить короткий хвост речи.
            min_windows = (min_samples + frame - 1) // frame
            last = min(start + max_windows, end - min_windows)
            first = min(last, start + max(min_windows, max_windows * 3 // 4))
            cut = first + int(np.argmin(levels[first : last + 1]))
            yield start * frame, cut * frame
            start = cut
        end_sample = min(end * frame, audio.frames)
        if end_sample - start * frame >= min_samples:
            yield start * frame, end_sample


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--recordings", type=Path, required=True, help="WAV или каталог с WAV (рекурсивно)"
    )
    ap.add_argument("--out", type=Path, required=True, help="Новый каталог")
    ap.add_argument(
        "--pause", type=float, default=0.45, help="Минимальная пауза для разреза в секундах"
    )
    ap.add_argument("--silence-db", type=float, default=-40.0, help="Порог тишины по СКЗ в dBFS")
    ap.add_argument("--min-sec", type=float, default=MIN_SEC)
    ap.add_argument("--max-sec", type=float, default=MAX_SEC)
    ap.add_argument("--asr-batch", type=int, default=8)
    ap.add_argument(
        "--no-asr", action="store_true", help="Оставить подписи пустыми для ручного заполнения"
    )
    args = ap.parse_args()

    if not (MIN_SEC <= args.min_sec <= args.max_sec / 2 <= MAX_SEC / 2):
        ap.error(f"Нужно: {MIN_SEC} <= --min-sec <= половина --max-sec; --max-sec <= {MAX_SEC}")
    if not (0 < args.pause <= args.max_sec and -120 <= args.silence_db < 0 and args.asr_batch >= 1):
        ap.error("Неверные --pause, --silence-db или --asr-batch")
    root = args.recordings
    if root.is_file() and root.suffix.lower() == ".wav":
        sources, root = [root], root.parent
    elif root.is_dir():
        sources = sorted(p for p in root.rglob("*") if p.suffix.lower() == ".wav" and p.is_file())
    else:
        ap.error("--recordings должен указывать на WAV или каталог")
    if not sources:
        ap.error(f"Нет WAV в {root}")
    if not args.no_asr:
        from evaluation.asr import transcribe

    try:
        args.out.mkdir(parents=True)
    except FileExistsError:
        ap.error(f"Каталог вывода уже существует: {args.out}")
    clips = args.out / "wav"
    clips.mkdir()
    count = 0
    batch = []
    with (args.out / "recordings.jsonl").open("x", encoding="utf-8") as file:

        def flush() -> None:
            if not batch:
                return
            if not args.no_asr:
                texts = transcribe([str(args.out / row["audio"]) for row in batch], args.asr_batch)
                for row, text in zip(batch, texts, strict=True):
                    row["text"] = text
            file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in batch)
            file.flush()
            batch.clear()

        for source in sources:
            rel = source.relative_to(root).as_posix()
            prefix = hashlib.sha256(rel.encode()).hexdigest()[:16]
            with sf.SoundFile(source) as audio:
                for start, end in segment(
                    audio, args.min_sec, args.max_sec, args.pause, args.silence_db
                ):
                    uid = f"{prefix}-{start}"
                    path = clips / f"{uid}.wav"
                    audio.seek(start)
                    samples = audio.read(end - start, dtype="float32", always_2d=True)
                    # Исходник открыт только на чтение; клипы сохраняют частоту и каналы.
                    with path.open("xb") as output:
                        sf.write(output, samples, audio.samplerate, format="WAV", subtype="PCM_16")
                    batch.append(
                        {
                            "id": uid,
                            "audio": path.relative_to(args.out).as_posix(),
                            "text": "",
                            "source": rel,
                            "start_sec": round(start / audio.samplerate, 4),
                            "end_sec": round(end / audio.samplerate, 4),
                        }
                    )
                    count += 1
                    if len(batch) == args.asr_batch:
                        flush()
        flush()
    if not count:
        print("Не найдено пригодных сегментов: проверьте порог тишины и длительности.")
        return 3
    print(f"Сегментов: {count} → {args.out}; проверьте подписи и границы вручную.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
