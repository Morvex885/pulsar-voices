#!/usr/bin/env python3
"""Офлайн-страница слепого теста с 2–6 вариантами и отдельным ключом."""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABELS = "ABCDEF"
COUNT = {
    2: "два варианта",
    3: "три варианта",
    4: "четыре варианта",
    5: "пять вариантов",
    6: "шесть вариантов",
}
SR = 22050

PAGE = """<!doctype html><html lang=ru><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Слепой тест голосов</title>
<style>:root{--bg:#fff;--fg:#1a1a1a;--m:#666;--l:#ddd}@media(prefers-color-scheme:dark){:root{--bg:#16181c;--fg:#e8e8e8;--m:#999;--l:#333}}
body{background:var(--bg);color:var(--fg);font:16px system-ui;margin:0 auto;max-width:1100px;padding:16px}h1{font-size:1.3rem}p{color:var(--m)}
table{width:100%%;border-collapse:collapse}td,th{padding:10px 6px;border-bottom:1px solid var(--l);vertical-align:top;text-align:left}
audio{width:100%%;min-width:180px}label{display:block;font-size:14px;margin-top:4px}b.l{font-size:1.1rem}
textarea{width:100%%;height:8em;margin-top:8px}button{font-size:1rem;padding:8px 16px;margin-top:12px}
@media(max-width:800px){table,tbody,tr,td,th{display:block}thead{display:none}}</style>
<h1>Слепой тест: какие голоса хороши?</h1>
<p>В каждой строке %(count)s одной фразы (%(labels_text)s) в случайном порядке. Прослушайте все.
Отметьте «ошибка ударения», если слово сказано с неправильным ударением; «артефакт» — если есть
хрип, металлический звук, проглоченный или искажённый звук; «хорошо» — у каждого варианта, который
вас устраивает (можно несколько); «лучший» — один вариант в строке, если какой-то всё же лучше
остальных (можно не выбирать). В конце нажмите «Скопировать результат» и сохраните JSON в файл.</p>
<table><thead><tr><th>Фраза%(heads)s</thead><tbody>
%(rows)s
</tbody></table>
<button id=copy type=button>Скопировать результат</button>
<textarea id=out readonly placeholder="Здесь появится результат"></textarea>
<script>
const PHRASES = %(phrases)s, LABELS = %(labels)s;
function collect() {
  const res = {};
  for (const p of PHRASES) {
    const row = {};
    for (const l of LABELS) {
      row[l] = {
        stress: document.getElementById(`s-${p}-${l}`).checked,
        artifact: document.getElementById(`a-${p}-${l}`).checked,
        good: document.getElementById(`g-${p}-${l}`).checked,
      };
    }
    const best = document.querySelector(`input[name="best-${p}"]:checked`);
    row.best = best ? best.value : null;
    res[p] = row;
  }
  return res;
}
document.getElementById("copy").addEventListener("click", async () => {
  const text = JSON.stringify(collect());
  const out = document.getElementById("out");
  out.value = text;
  try { await navigator.clipboard.writeText(text); out.placeholder = ""; alert("Скопировано"); }
  catch (e) { out.select(); document.execCommand("copy"); }
});
</script></html>
"""

CELL = """<td><b class=l>%(l)s</b><audio controls preload=none src="data:audio/wav;base64,%(b64)s"></audio>
<label><input type=checkbox id="s-%(p)d-%(l)s"> ошибка ударения</label>
<label><input type=checkbox id="a-%(p)d-%(l)s"> артефакт</label>
<label><input type=checkbox id="g-%(p)d-%(l)s"> хорошо</label>
<label><input type=radio name="best-%(p)d" value="%(l)s"> лучший</label></td>"""


def wav_b64(path: Path) -> str:
    import librosa
    import soundfile as sf

    audio, _ = librosa.load(str(path), sr=SR, mono=True)
    buf = io.BytesIO()
    sf.write(buf, audio, SR, format="WAV", subtype="PCM_16")
    return base64.b64encode(buf.getvalue()).decode()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--systems", required=True, help="2–6 comma-separated LABEL[=DIR]")
    ap.add_argument("--phrases", default=str(HERE / "phrases.txt"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--phrase-ids", help="номера с 1, например 1-8,10,11; по умолчанию все")
    args = ap.parse_args()

    systems = {}
    for spec in args.systems.split(","):
        label, _, directory = spec.partition("=")
        if not label or label in systems:
            ap.error(f"пустое или повторное имя системы: {spec!r}")
        systems[label] = directory or label
    if not 2 <= len(systems) <= len(LABELS):
        ap.error(f"нужно от 2 до {len(LABELS)} систем")
    if len({(Path(args.run) / d).resolve() for d in systems.values()}) != len(systems):
        ap.error("системы должны указывать на разные каталоги")
    labels = LABELS[: len(systems)]
    run = Path(args.run)
    texts = [
        ln.strip()
        for ln in Path(args.phrases).read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    if args.phrase_ids:
        phrase_ids = []
        for part in args.phrase_ids.split(","):
            lo, _, hi = part.partition("-")
            if not lo.isdecimal() or (hi and not hi.isdecimal()):
                ap.error(f"неверный номер фразы: {part!r}")
            start, end = int(lo), int(hi or lo)
            if not 1 <= start <= end <= len(texts):
                ap.error(f"за пределами списка фраз: {part!r}")
            phrase_ids.extend(range(start, end + 1))
        if len(set(phrase_ids)) != len(phrase_ids):
            ap.error("номера фраз не должны повторяться")
    else:
        phrase_ids = list(range(1, len(texts) + 1))
    if not phrase_ids:
        ap.error("нет фраз")
    if Path(args.out).resolve() == Path(args.key).resolve():
        ap.error("--out и --key должны быть разными файлами")
    rng = random.Random(args.seed)
    rows, key = [], {}
    for p in phrase_ids:
        order = list(systems)
        rng.shuffle(order)
        key[str(p)] = dict(zip(labels, order))
        cells = []
        for label, name in zip(labels, order):
            wav = run / systems[name] / f"p{p:02d}.wav"
            if not wav.exists():
                sys.exit(f"missing {wav}")
            cells.append(CELL % {"l": label, "p": p, "b64": wav_b64(wav)})
        rows.append(f"<tr><td>{p}. {html.escape(texts[p - 1])}</td>{''.join(cells)}</tr>")

    page = PAGE % {
        "rows": "\n".join(rows),
        "phrases": json.dumps(phrase_ids),
        "labels": json.dumps(list(labels)),
        "count": COUNT[len(labels)],
        "labels_text": ", ".join(labels),
        "heads": "".join(f"<th>{lb}" for lb in labels),
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(page, encoding="utf-8")
    meta = {
        "run": str(run),
        "seed": args.seed,
        "systems": systems,
        "phrases": {str(p): texts[p - 1] for p in phrase_ids},
        "key": key,
    }
    Path(args.key).parent.mkdir(parents=True, exist_ok=True)
    Path(args.key).write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{args.out}: {len(page) / 1e6:.1f} MB; key → {args.key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
