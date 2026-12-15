"""Точность выбора ударения у омографов и время обработки предложений."""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

from metrics import CYR_VOWELS, PH_PUNCT, mitrokun_data_dir, ph_stress, phonemize

STRESS = "\u0301"
MARK_WORD = re.compile(rf"[\w{STRESS}+]+(?:-[\w{STRESS}+]+)*")
RESOLVERS = ("fork", "fork_fixed", "espeak_only", "ruaccent", "fork_ruaccent", "silero_full")
ESPEAK_FALLBACK = ("fork", "fork_fixed", "espeak_only", "fork_ruaccent")


def key(word: str) -> str:
    return word.replace("+", "").replace(STRESS, "").lower().replace("ё", "е")


def marked_stress(word: str) -> set[int] | None:
    """Индексы гласных с «+» перед буквой или U+0301 после неё, иначе «ё»."""
    n, marks, yo, plus = -1, set(), set(), False
    for ch in word.lower():
        if ch == "+":
            plus = True
        elif ch == STRESS:
            if n >= 0:
                marks.add(n)
        elif ch in CYR_VOWELS:
            n += 1
            if plus:
                marks.add(n)
            if ch == "ё":
                yo.add(n)
            plus = False
    return marks or yo or None


def show(word: str, idx: set[int] | None) -> str:
    if not idx:
        return f"{key(word)}(—)"
    out, n = [], -1
    for ch in key(word):
        out.append(ch)
        if ch in CYR_VOWELS:
            n += 1
            if n in idx:
                out.append(STRESS)
    return "".join(out)


def load_gold(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE), 2):
            gold = marked_stress(r["target"])
            if not gold or len(gold) != 1 or "+" not in r["target"]:
                sys.exit(f"{path}:{i}: target {r['target']!r} needs exactly one '+' before a vowel")
            hits = [w for w in MARK_WORD.findall(r["sentence"]) if key(w) == key(r["target"])]
            if len(hits) != 1:
                sys.exit(
                    f"{path}:{i}: target {key(r['target'])!r} occurs {len(hits)}× in the sentence"
                )
            rows.append(
                {
                    "line": i,
                    "sentence": r["sentence"],
                    "target": r["target"],
                    "key": key(r["target"]),
                    "gold": sorted(gold),
                    "note": r["note"],
                    "flag": (r.get("flag") or "").strip(),
                    "hard": "hard" in r["note"],
                }
            )
    return rows


def ruaccent_outputs(python: str, texts: list[str], threads: int, repeat: int) -> dict:
    proc = subprocess.run(
        [
            python,
            str(HERE / "ruaccent_jsonl.py"),
            "--threads",
            str(threads),
            "--repeat",
            str(repeat),
        ],
        input=json.dumps(texts, ensure_ascii=False),
        capture_output=True,
        check=False,
        text=True,
    )
    if proc.returncode:
        sys.exit(f"ruaccent helper failed:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def answer(text: str, tkey: str, phonemes: str | None) -> dict:
    """Разметка целевого слова, а при её отсутствии — ударение eSpeak."""
    words = MARK_WORD.findall(text)
    idx = next((i for i, w in enumerate(words) if key(w) == tkey), None)
    if idx is None:
        return {"src": "missing", "got": None, "word": None}
    word = words[idx]
    res = {"word": word}
    if phonemes is not None:
        ph_words = [w for w in (PH_PUNCT.sub("", w) for w in phonemes.split()) if w]
        if len(ph_words) == len(words):
            res["ph"] = ph_words[idx]
            res["espeak"] = sorted(ph_stress(ph_words[idx])[1])
        else:
            res["ph_unaligned"] = [len(words), len(ph_words)]
    marked = marked_stress(word)
    if marked:
        res.update(src="mark" if (STRESS in word or "+" in word) else "yo", got=sorted(marked))
    elif phonemes is None:
        res.update(src="none", got=None)
    elif "espeak" in res:
        res.update(src="espeak", got=res["espeak"] or None)
    else:
        res.update(src="unaligned", got=None)
    return res


def timed(fn, arg, repeat: int) -> tuple[str, float]:
    secs = []
    for _ in range(repeat):
        s = time.perf_counter()
        text = fn(arg)
        secs.append(time.perf_counter() - s)
    return text, statistics.median(secs)


def acc_str(rows: list[dict], name: str) -> str:
    ok = sum(r["res"][name]["ok"] for r in rows)
    return f"{ok / len(rows):.3f} ({ok}/{len(rows)})" if rows else "—"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument(
        "--gold",
        type=Path,
        default=HERE / "homographs_gold.tsv",
        help="TSV: sentence, target, note, flag",
    )
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--ruaccent-python", help="Python с RUAccent для двух дополнительных вариантов")
    args = ap.parse_args()
    if args.threads < 1 or args.repeat < 1:
        ap.error("--threads и --repeat должны быть положительными")
    rows = load_gold(args.gold)
    if not rows:
        ap.error("в TSV нет примеров")
    data_dir = mitrokun_data_dir()

    import torch

    torch.set_num_threads(args.threads)
    import textprep
    from wyoming_piper.handler import preprocess_text_for_stress

    sentences = list(dict.fromkeys(r["sentence"] for r in rows))
    fixed_acc = textprep.accentor()
    acc = fixed_acc.accentor  # Silero без правил проекта.
    norm = {s: textprep.normalize(s) for s in sentences}

    def fork_fn(s: str) -> str:
        return preprocess_text_for_stress(textprep.normalize(s), acc)

    first = sentences[0]
    fork_fn(first)
    textprep.prepare_text(first)
    acc(norm[first])
    fork, fixed, silero, t_fork, t_fixed, t_silero = {}, {}, {}, [], [], []
    for s in sentences:
        fork[s], elapsed = timed(fork_fn, s, args.repeat)
        t_fork.append(elapsed)
        fixed[s], elapsed = timed(textprep.prepare_text, s, args.repeat)
        t_fixed.append(elapsed)
        silero[s], elapsed = timed(acc, norm[s], args.repeat)
        t_silero.append(elapsed)

    texts = {
        "fork": fork,
        "fork_fixed": fixed,
        "silero_full": silero,
        "espeak_only": {s: preprocess_text_for_stress(norm[s], None) for s in sentences},
    }
    timing = {"silero": t_silero, "fork": t_fork, "fork_fixed": t_fixed}
    metadata = {}
    if args.ruaccent_python:
        print("RUAccent…", flush=True)
        ra = ruaccent_outputs(
            args.ruaccent_python, [norm[s] for s in sentences], args.threads, args.repeat
        )
        ra_out = {s: it["out"] for s, it in zip(sentences, ra["items"], strict=True)}
        by_norm = {norm[s]: ra_out[s] for s in sentences}
        texts["ruaccent"] = ra_out
        texts["fork_ruaccent"] = {
            s: preprocess_text_for_stress(norm[s], by_norm.__getitem__) for s in sentences
        }
        timing["ruaccent"] = [it["sec"] for it in ra["items"]]
        metadata.update(ruaccent_load_sec=ra["load_sec"], ruaccent_maxrss_mb=ra["maxrss_mb"])

    resolvers = [n for n in RESOLVERS if n in texts]
    fallback = [n for n in ESPEAK_FALLBACK if n in texts]
    to_ph = sorted({texts[n][s] for n in fallback for s in sentences})
    print(f"eSpeak (mitrokun): {len(to_ph)} текстов…", flush=True)
    ph = dict(zip(to_ph, phonemize(data_dir, to_ph)))

    for r in rows:
        s = r["sentence"]
        r["res"] = {}
        for n in resolvers:
            t = texts[n][s]
            a = answer(t, r["key"], ph[t] if n in ESPEAK_FALLBACK else None)
            a["text"] = t
            a["ok"] = a["got"] == r["gold"]
            r["res"][n] = a

    sure = [r for r in rows if r["flag"] != "?"]
    hard = [r for r in sure if r["hard"]]
    md = [
        (
            f"# Омографы: {len(rows)} строк ({len(sure)} без флага «?», {len(hard)} из них hard), "
            f"{len(sentences)} предложений, {len({r['key'] for r in rows})} слов"
        ),
        "",
        f"Потоки Torch: {args.threads}, повторов: {args.repeat}; eSpeak: mitrokun.",
        "",
        "| resolver | все строки | без «?» | hard без «?» | src (mark/yo/espeak/unaligned/none) |",
        "|---|---|---|---|---|",
    ]
    for n in resolvers:
        src = collections.Counter(r["res"][n]["src"] for r in rows)
        md.append(
            f"| {n} | {acc_str(rows, n)} | {acc_str(sure, n)} | {acc_str(hard, n)} | "
            f"{src['mark']}/{src['yo']}/{src['espeak']}/{src['unaligned']}/{src['none'] + src['missing']} |"
        )
    # Проверяем, дошла ли разметка до фонем.
    ignored = [
        (r["line"], n, r["res"][n]["word"], r["res"][n].get("ph"))
        for r in rows
        for n in fallback
        if r["res"][n]["src"] == "mark"
        and "espeak" in r["res"][n]
        and r["res"][n]["espeak"] != r["res"][n]["got"]
    ]
    md += ["", f"Метка ударения на целевом слове не дошла до espeak: {len(ignored)}"]
    md += [f"- строка {ln} {n}: {w} → `{p}`" for ln, n, w, p in ignored]

    md += [
        "",
        "## По словам (без «?»): правильно/всего",
        "",
        "| слово | чтение | n | " + " | ".join(resolvers) + " |",
        "|---|---|---|" + "---|" * len(resolvers),
    ]
    groups = collections.defaultdict(list)
    for r in sure:
        groups[(r["key"], show(r["key"], set(r["gold"])))].append(r)
    for (k, reading), rs in sorted(groups.items()):
        cells = [f"{sum(x['res'][n]['ok'] for x in rs)}" for n in resolvers]
        md.append(f"| {k} | {reading} | {len(rs)} | " + " | ".join(cells) + " |")

    md += [
        "",
        "## Время на предложение, мс (CPU)",
        "",
        "| что | медиана | p90 | макс |",
        "|---|---|---|---|",
    ]

    def tline(name, xs):
        xs = sorted(x * 1000 for x in xs)
        return f"| {name} | {statistics.median(xs):.1f} | {xs[int(0.9 * (len(xs) - 1))]:.1f} | {xs[-1]:.1f} |"

    md += [tline(name, times) for name, times in timing.items()]
    if args.ruaccent_python:
        md += [
            "",
            f"RUAccent: загрузка {ra['load_sec']:.1f} с, пиковый RSS {ra['maxrss_mb']:.0f} МиБ.",
        ]
    for n in resolvers:
        errs = [r for r in rows if not r["res"][n]["ok"]]
        md += ["", f"## Ошибки {n}: {len(errs)}", ""]
        for r in errs:
            a = r["res"][n]
            extra = f" `{a['ph']}`" if a.get("ph") and a["src"] != "mark" else ""
            md.append(
                f"- {r['line']}{' ?' if r['flag'] else ''} «{r['sentence']}» — нужно "
                f"{show(r['key'], set(r['gold']))}, получено {show(r['key'], set(a['got'] or []))} "
                f"[{a['src']}]{extra}"
            )
    flagged = [r for r in rows if r["flag"] == "?"]
    md += ["", f"## Строки с флагом «?»: {len(flagged)}", ""]
    for r in flagged:
        got = ", ".join(f"{n} {show(r['key'], set(r['res'][n]['got'] or []))}" for n in resolvers)
        md.append(
            f"- {r['line']} «{r['sentence']}» (эталон {show(r['key'], set(r['gold']))}; {r['note']}): {got}"
        )

    report = "\n".join(md) + "\n"
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.md").write_text(report, encoding="utf-8")
    result = {
        "rows": rows,
        "timing_ms": {name: [x * 1000 for x in times] for name, times in timing.items()},
        **metadata,
    }
    (args.out / "results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
