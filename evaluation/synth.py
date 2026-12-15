#!/usr/bin/env python3
"""Одинаковые фразы для нескольких голосов Wyoming TTS."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


STRESS = "\u0301"


def parse_system(spec: str) -> dict:
    name, _, addr = spec.partition("=")
    host, _, tail = addr.partition(":")
    port, _, voice = tail.partition(":")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or not host or not port.isdecimal():
        raise argparse.ArgumentTypeError(f"Ожидается NAME=host:port[:voice]: {spec!r}")
    number = int(port)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError(f"Недопустимый порт: {number}")
    return {"name": name, "host": host, "port": number, "voice": voice or None}


def load_items(phrases: Path, heldout: Path | None) -> list[dict]:
    lines = [ln.strip() for ln in phrases.read_text(encoding="utf-8").splitlines() if ln.strip()]
    items = [{"id": f"p{i:02d}", "text": t} for i, t in enumerate(lines, 1)]
    if heldout:
        with heldout.open(encoding="utf-8", newline="") as f:
            rows = [r for r in csv.reader(f, delimiter="|") if r]
        for i, row in enumerate(rows, 1):
            if len(row) < 2:
                raise ValueError(f"{heldout}: в строке {i} нет текста")
            # По возможности отправляем исходный текст с ручными ударениями.
            text = row[2] if len(row) > 2 and row[2].strip() else row[1].replace(STRESS, "")
            items.append({"id": f"h{i:02d}", "text": text.strip(), "ref": row[0]})
    return items


async def run_system(sys_: dict, items: list[dict], out: Path) -> None:
    from wyoming_tts import synthesize

    d = out / sys_["name"]
    d.mkdir(parents=True)
    host, port, voice = sys_["host"], sys_["port"], sys_["voice"]
    await synthesize(host, port, items[0]["text"], voice)  # Прогрев не измеряем.
    records = []
    for it in items:
        r = await synthesize(host, port, it["text"], voice)
        wav = d / f"{it['id']}.wav"
        r.write_wav(str(wav))
        rec = {
            **it,
            "file": wav.name,
            "duration": r.duration,
            "elapsed": r.elapsed,
            "rtf": r.rtf,
            "ttfa": r.ttfa,
            "rate": r.rate,
        }
        records.append(rec)
        print(
            f"{sys_['name']} {it['id']}: {r.duration:5.2f}s TTFA {r.ttfa:.3f}s RTF {r.rtf:.3f} | {it['text']}"
        )
    total_dur = sum(r["duration"] for r in records)
    ttfas = sorted(r["ttfa"] for r in records)
    summary = {
        **sys_,
        "n": len(records),
        "rtf_mean": sum(r["rtf"] for r in records) / len(records),
        "rtf_total": sum(r["elapsed"] for r in records) / total_dur,
        "ttfa_median": statistics.median(ttfas),
        "ttfa_p90": ttfas[math.ceil(0.9 * len(ttfas)) - 1],
        "items": records,
    }
    (d / "synth.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )


async def amain(args: argparse.Namespace) -> None:
    items = load_items(Path(args.phrases), Path(args.heldout) if args.heldout else None)
    if not items:
        sys.exit("Нет фраз для синтеза.")
    out = Path(args.out)
    for s in args.system:
        if (out / s["name"]).exists():
            sys.exit(f"Каталог системы уже существует: {out / s['name']}")
    for s in args.system:
        await run_system(s, items, out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--system", type=parse_system, action="append", required=True, help="NAME=host:port[:voice]"
    )
    ap.add_argument("--phrases", default=str(HERE / "phrases.txt"))
    ap.add_argument("--heldout", help="heldout.csv из training/prepare_dataset.py")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    names = [s["name"] for s in args.system]
    if len(set(names)) != len(names):
        ap.error("duplicate system names")
    asyncio.run(amain(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
