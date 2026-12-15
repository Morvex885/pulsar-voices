#!/usr/bin/env python3
"""Сводка отметок слепого теста по JSON ответов и отдельному ключу."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("key")
    ap.add_argument("answers")
    args = ap.parse_args()

    key = json.loads(Path(args.key).read_text(encoding="utf-8"))
    answers = json.loads(Path(args.answers).read_text(encoding="utf-8"))
    names = list(key["systems"])
    if not isinstance(answers, dict) or set(answers) != set(key["key"]):
        ap.error("набор фраз в ответах не совпадает с ключом")

    stats = {n: {"stress": [], "artifact": [], "good": 0, "best": 0} for n in names}
    ties, none_good, no_best = [], [], []
    for p, labels in key["key"].items():
        row = answers[p]
        if not isinstance(row, dict) or set(row) != {"best", *labels}:
            ap.error(f"фраза {p}: варианты не совпадают с ключом")
        best = row["best"]
        if best is not None and (not isinstance(best, str) or best not in labels):
            ap.error(f"фраза {p}: неверный «лучший» вариант")
        good = []
        for label, name in labels.items():
            cell = row[label]
            if (
                not isinstance(cell, dict)
                or set(cell) != {"stress", "artifact", "good"}
                or any(not isinstance(value, bool) for value in cell.values())
            ):
                ap.error(f"фраза {p}, вариант {label}: неверные отметки")
            if cell.get("stress"):
                stats[name]["stress"].append(int(p))
            if cell.get("artifact"):
                stats[name]["artifact"].append(int(p))
            if cell.get("good"):
                stats[name]["good"] += 1
                good.append(name)
        if len(good) > 1:
            ties.append((int(p), sorted(good)))
        elif not good:
            none_good.append(int(p))
        if best is not None:
            stats[labels[best]]["best"] += 1
        else:
            no_best.append(int(p))

    print(
        f"{'система':<10} {'ударения':>9} {'артефакты':>10} {'хорошо':>7} {'лучший':>7}"
        "  фразы с ошибками ударения / артефактами"
    )
    for n, s in stats.items():
        print(
            f"{n:<10} {len(s['stress']):>9} {len(s['artifact']):>10} {s['good']:>7} {s['best']:>7}"
            f"  {s['stress']} / {s['artifact']}"
        )
    if ties:
        print("несколько «хорошо» в строке: " + "; ".join(f"{p}: {'+'.join(g)}" for p, g in ties))
    if none_good:
        print(f"ни одного «хорошо»: {none_good}")
    if no_best:
        print(f"«лучший» не выбран: {no_best}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
