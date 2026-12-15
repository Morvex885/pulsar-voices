#!/usr/bin/env python3
"""Метрики прогона synth.py → metrics.json и metrics.md."""

from __future__ import annotations

import argparse
import filecmp
import json
import math
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "training"))

SR = 22050
HOP = 256
N_FFT = 1024
ESPEAK_FILES = ("ru_dict", "phondata-manifest", "phonindex", "phontab", "phondata")

CYR_VOWELS = set("аеёиоуыэюя")
PH_VOWELS = set("aɑʌəeɛiɪɨyoɵuʊɐ")
PH_PUNCT = re.compile(r"[.,!?;:\"«»…—–()\-]")
WORD = re.compile(r"[\w+]+(?:-[\w+]+)*")


def mitrokun_data_dir() -> Path:
    """Проверить, что Piper использует подготовленные данные eSpeak."""
    import piper

    installed = Path(piper.__file__).parent / "espeak-ng-data"
    overlay = REPO / "build" / "overlay" / "piper" / "espeak-ng-data"
    for name in ESPEAK_FILES:
        if not (overlay / name).is_file():
            sys.exit("Нет данных eSpeak в build/overlay; выполните tools/prepare.py fetch.")
        if not (installed / name).is_file() or not filecmp.cmp(
            overlay / name, installed / name, shallow=False
        ):
            sys.exit(f"Установленный eSpeak: {name} не совпадает с build/overlay.")
    return installed


def _phonemize_worker(data_dir: str, texts: list[str]) -> list[str]:
    from piper.phonemize_espeak import EspeakPhonemizer

    ph = EspeakPhonemizer(data_dir)
    return [" ".join("".join(s) for s in ph.phonemize("ru", t)) for t in texts]


def phonemize(data_dir: Path, texts: list[str]) -> list[str]:
    import multiprocessing as mp

    with mp.get_context("spawn").Pool(1) as pool:
        return pool.apply(_phonemize_worker, (str(data_dir), texts))


def ref_stress(word: str) -> tuple[int, set[int]]:
    """Слово с разметкой → число гласных и индексы ударных гласных."""
    n, marked, yo, plus = 0, set(), set(), False
    for ch in word.lower():
        if ch == "+":
            plus = True
        elif ch in CYR_VOWELS:
            if plus:
                marked.add(n)
            if ch == "ё":
                yo.add(n)
            n += 1
            plus = False
    return n, marked or yo


def ph_stress(word: str) -> tuple[int, set[int]]:
    """Фонемы слова → число гласных и индексы гласных после ˈ."""
    n, stressed, pending = 0, set(), False
    for ch in word:
        if ch == "ˈ":
            pending = True
        elif ch in PH_VOWELS:
            if pending:
                stressed.add(n)
            n += 1
            pending = False
    return n, stressed


def score_stress(ref_text: str, phonemes: str) -> dict:
    ref_words = WORD.findall(ref_text)
    ph_words = [w for w in (PH_PUNCT.sub("", w) for w in phonemes.split()) if w]
    if len(ref_words) != len(ph_words):
        return {
            "aligned": False,
            "ref_words": len(ref_words),
            "ph_words": len(ph_words),
            "words": [],
        }
    words = []
    for rw, pw in zip(ref_words, ph_words):
        if not re.fullmatch(r"[а-яё+\-]+", rw.lower()):
            continue
        n, ref = ref_stress(rw)
        if n < 2 or not ref:
            continue
        pn, got = ph_stress(pw)
        words.append(
            {
                "word": rw,
                "phonemes": pw,
                "ref": sorted(ref),
                "got": sorted(got),
                "vowels": [n, pn],
                "ok": ref == got,
            }
        )
    return {"aligned": True, "words": words}


def stress_metrics(texts: list[str], data_dir: Path) -> list[dict]:
    from textprep import STRESS, accentor, prepare_text

    prepared = [prepare_text(t) for t in texts]
    phonemes = phonemize(data_dir, prepared)
    acc = accentor()
    out = []
    for p, ph in zip(prepared, phonemes):
        ref = acc(p.replace(STRESS, ""))
        out.append({"prepared": p, "reference": ref, "phonemes": ph, **score_stress(ref, ph)})
    return out


# ---------------------------------------------------------------- Акустическое сравнение


def _load(path: Path):
    import librosa

    y, _ = librosa.load(str(path), sr=SR, mono=True)
    y, _ = librosa.effects.trim(y, top_db=40)
    return y


def acoustic_features(path: Path) -> dict:
    import librosa
    import numpy as np

    y = _load(path)
    mfcc = librosa.feature.mfcc(y=y, sr=SR, n_mfcc=13, n_fft=N_FFT, hop_length=HOP)
    f0, voiced, _ = librosa.pyin(y, fmin=70, fmax=500, sr=SR, frame_length=N_FFT, hop_length=HOP)
    n = min(mfcc.shape[1], len(f0))
    logf0 = np.where(voiced[:n], np.log(np.nan_to_num(f0[:n], nan=1.0)), np.nan)
    return {"mfcc": mfcc[:, :n], "logf0": logf0}


def compare(a: dict, b: dict) -> dict:
    import librosa
    import numpy as np

    xa = a["mfcc"] - a["mfcc"].mean(axis=1, keepdims=True)
    xb = b["mfcc"] - b["mfcc"].mean(axis=1, keepdims=True)
    acc, path = librosa.sequence.dtw(X=xa, Y=xb, metric="euclidean")
    path = path[::-1]
    i, j = path[:, 0], path[:, 1]
    dtw = float(acc[-1, -1] / len(path))
    # Переводим MFCC из шкалы дБ в кепстр логарифма амплитуды.
    diff = (a["mfcc"][1:, i] - b["mfcc"][1:, j]) * (math.log(10) / 20)
    mcd = float(np.mean(10 / math.log(10) * np.sqrt(2 * np.sum(diff**2, axis=0))))
    fa, fb = a["logf0"][i], b["logf0"][j]
    both = ~np.isnan(fa) & ~np.isnan(fb)
    f0r = None
    if both.sum() >= 20:
        a_voiced, b_voiced = fa[both], fb[both]
        if np.ptp(a_voiced) and np.ptp(b_voiced):
            f0r = float(np.corrcoef(a_voiced, b_voiced)[0, 1])
    return {"dtw": dtw, "mcd_like": mcd, "f0_r": f0r, "f0_pairs": int(both.sum())}


# ---------------------------------------------------------------- Модели


def utmos_scores(paths: list[Path]) -> list[float]:
    import soundfile as sf
    import torch

    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    model = torch.hub.load("tarepan/SpeechMOS:v1.2.0", "utmos22_strong", trust_repo=True)
    model = model.to(device).eval()
    out = []
    with torch.inference_mode():
        for p in paths:
            audio, sr = sf.read(p, dtype="float32", always_2d=True)
            wave = torch.from_numpy(audio.mean(axis=1)).unsqueeze(0).to(device)
            out.append(float(model(wave, sr).mean()))
    del model
    torch.cuda.empty_cache()
    return out


def ecapa_embeddings(paths: list[Path]):
    import torch
    from asr import load_16k
    from speechbrain.inference.speaker import EncoderClassifier

    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    enc = EncoderClassifier.from_hparams(
        source="speechbrain/spkrec-ecapa-voxceleb",
        savedir=str(REPO / "build" / "evaluation-models" / "spkrec-ecapa-voxceleb"),
        run_opts={"device": dev},
    )
    embs = []
    with torch.inference_mode():
        for p in paths:
            wav = torch.from_numpy(load_16k(str(p))).unsqueeze(0).to(dev)
            e = enc.encode_batch(wav).squeeze().float().cpu()
            embs.append(e / e.norm())
    del enc
    torch.cuda.empty_cache()
    return embs


def run_asr(paths: list[Path], batch_size: int) -> list[str]:
    import asr
    import torch

    out = asr.transcribe([str(p) for p in paths], batch_size=batch_size)
    asr._pipe.cache_clear()
    torch.cuda.empty_cache()
    return out


# ---------------------------------------------------------------- Отчёт


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _fmt(x, nd=3):
    return "—" if x is None else f"{x:.{nd}f}"


def subset_cer(records: list[dict], prefix: str) -> float | None:
    pairs = [
        (r["ref_norm"], r["hyp_norm"])
        for r in records
        if r["id"].startswith(prefix) and r.get("ref_norm")
    ]
    if not pairs:
        return None
    import jiwer

    refs, hyps = zip(*pairs)
    return float(jiwer.cer(list(refs), list(hyps)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--systems", help="имена систем через запятую; по умолчанию все")
    ap.add_argument("--asr", action="store_true", help="посчитать CER через Whisper")
    ap.add_argument("--utmos", action="store_true", help="оценить UTMOS22")
    ap.add_argument("--asr-batch", type=int, default=8, help="размер батча Whisper")
    ap.add_argument("--stress", action="append", default=[], metavar="NAME=mitrokun|DIR")
    ap.add_argument("--train-wavs", type=Path, help="WAV для центроида ECAPA (до 50)")
    ap.add_argument("--originals", type=Path, help="парные WAV с именами pNN.wav")
    ap.add_argument("--heldout-wavs", type=Path, help="WAV из колонки ref в synth.json")
    ap.add_argument("--ref-system", help="система с парными WAV для сравнения по id")
    args = ap.parse_args()

    run = Path(args.run)
    names = (
        args.systems.split(",")
        if args.systems
        else sorted(p.parent.name for p in run.glob("*/synth.json"))
    )
    if not names:
        ap.error("не найдено систем с synth.json")
    synth = {n: json.loads((run / n / "synth.json").read_text(encoding="utf-8")) for n in names}
    if any(not data["items"] for data in synth.values()):
        ap.error("в synth.json нет записей")
    if args.ref_system and args.ref_system not in synth:
        ap.error(f"--ref-system {args.ref_system}: неизвестная система")
    stress_kind = {}
    for spec in args.stress:
        name, _, kind = spec.partition("=")
        if name not in synth or not kind or name in stress_kind:
            ap.error(f"неверное --stress {spec}")
        if kind != "mitrokun" and not all((Path(kind) / f).is_file() for f in ESPEAK_FILES):
            ap.error(f"--stress {spec}: неполный каталог espeak-ng-data")
        stress_kind[name] = kind
    if args.asr_batch < 1:
        ap.error("--asr-batch должен быть положительным")

    def original(item: dict) -> Path | None:
        if args.originals and item["id"].startswith("p"):
            p = args.originals / f"{item['id']}.wav"
            return p if p.is_file() else None
        if args.heldout_wavs and "ref" in item:
            p = args.heldout_wavs / item["ref"]
            if not p.is_file():
                sys.exit(f"Не найден оригинал: {p}")
            return p
        return None

    rows = []
    for n in names:
        for it in synth[n]["items"]:
            rows.append((n, it, run / n / it["file"]))
    paths = [r[2] for r in rows]
    per = {
        (n, it["id"]): {
            "id": it["id"],
            "text": it["text"],
            "rtf": it["rtf"],
            "duration": it["duration"],
        }
        for n, it, _ in rows
    }

    if args.asr:
        import jiwer
        from textprep import asr_normalize

        print(f"Whisper: {len(paths)} файлов…", flush=True)
        for (n, it, _), hyp in zip(rows, run_asr(paths, args.asr_batch)):
            rec = per[n, it["id"]]
            ref, hyp_norm = asr_normalize(it["text"]), asr_normalize(hyp)
            rec.update(
                transcript=hyp,
                ref_norm=ref,
                hyp_norm=hyp_norm,
                cer=float(jiwer.cer(ref, hyp_norm)) if ref else None,
            )

    if args.utmos:
        print("UTMOS…", flush=True)
        for (n, it, _), score in zip(rows, utmos_scores(paths)):
            per[n, it["id"]]["utmos"] = score

    ref_sys = args.ref_system
    ref_idx = {it["id"]: k for k, (n, it, _) in enumerate(rows) if n == ref_sys}
    ref_paths = []
    ecapa_ref = None
    if args.train_wavs:
        pool = sorted(args.train_wavs.glob("*.wav"))
        if not pool:
            ap.error(f"нет WAV в {args.train_wavs}")
        ref_paths = random.Random(0).sample(pool, min(50, len(pool)))
        ecapa_ref = f"{len(ref_paths)} случайных WAV (seed 0) из {args.train_wavs}"
    if ref_paths or ref_idx:
        import torch

        print("ECAPA…", flush=True)
        embs = ecapa_embeddings(ref_paths + paths)
        sys_embs = embs[len(ref_paths) :]

        def centroid(samples):
            c = torch.stack(samples).mean(0)
            return c / c.norm()

        if ref_paths:
            center = centroid(embs[: len(ref_paths)])
            for (n, it, _), e in zip(rows, sys_embs):
                per[n, it["id"]]["ecapa"] = float(e @ center)
        if ref_idx:
            ref_c = centroid([sys_embs[k] for k in ref_idx.values()])
            for (n, it, _), e in zip(rows, sys_embs):
                rec = per[n, it["id"]]
                rec["ecapa_ref"] = float(e @ ref_c)
                if it["id"] in ref_idx:
                    rec["ecapa_pair"] = float(e @ sys_embs[ref_idx[it["id"]]])

    feat_cache: dict[Path, dict] = {}

    def feats(p: Path) -> dict:
        if p not in feat_cache:
            feat_cache[p] = acoustic_features(p)
        return feat_cache[p]

    for n, it, p in rows:
        o = original(it)
        if o is not None:
            per[n, it["id"]].update(compare(feats(p), feats(o)))
        if ref_sys and n != ref_sys and (k := ref_idx.get(it["id"])) is not None:
            _, reference, ref_wav = rows[k]
            if reference["text"] != it["text"]:
                sys.exit(f"{n} и {ref_sys}: разные тексты для {it['id']}")
            c = compare(feats(p), feats(ref_wav))
            per[n, it["id"]].update({f"{k}_ref": v for k, v in c.items()})

    stress = {}
    for n, kind in stress_kind.items():
        print(f"stress {n} ({kind} espeak data)…", flush=True)
        items = synth[n]["items"]
        data_dir = mitrokun_data_dir() if kind == "mitrokun" else Path(kind)
        res = stress_metrics([it["text"] for it in items], data_dir)
        for it, r in zip(items, res):
            per[n, it["id"]]["stress"] = r
        words = [w for r in res for w in r["words"]]
        stress[n] = {
            "data": kind,
            "accuracy": sum(w["ok"] for w in words) / len(words) if words else None,
            "words": len(words),
            "unaligned": sum(not r["aligned"] for r in res),
            "phrases": len(res),
        }

    systems = {}
    for n in names:
        recs = [per[n, it["id"]] for it in synth[n]["items"]]
        systems[n] = {
            "server": f"{synth[n]['host']}:{synth[n]['port']}",
            "voice": synth[n]["voice"],
            "n": len(recs),
            "cer": subset_cer(recs, ""),
            "cer_phrases": subset_cer(recs, "p"),
            "cer_heldout": subset_cer(recs, "h"),
            "cer_mean_utt": _mean([r.get("cer") for r in recs]),
            "utmos": _mean([r.get("utmos") for r in recs]),
            "ecapa": _mean([r.get("ecapa") for r in recs]),
            "dtw": _mean([r.get("dtw") for r in recs]),
            "mcd_like": _mean([r.get("mcd_like") for r in recs]),
            "f0_r": _mean([r.get("f0_r") for r in recs]),
            "n_vs_original": sum("dtw" in r for r in recs),
            "ecapa_ref": _mean([r.get("ecapa_ref") for r in recs]),
            "ecapa_pair": _mean([r.get("ecapa_pair") for r in recs]),
            "dtw_ref": _mean([r.get("dtw_ref") for r in recs]),
            "mcd_like_ref": _mean([r.get("mcd_like_ref") for r in recs]),
            "f0_r_ref": _mean([r.get("f0_r_ref") for r in recs]),
            "stress": stress.get(n),
            "rtf_mean": synth[n]["rtf_mean"],
            "ttfa_median": synth[n]["ttfa_median"],
            "ttfa_p90": synth[n]["ttfa_p90"],
            "items": recs,
        }

    result = {
        "run": str(run),
        "ecapa_reference": ecapa_ref,
        "ref_system": ref_sys,
        "systems": systems,
    }
    (run / "metrics.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    md = [
        f"# Метрики `{run.name}`",
        "",
        "| система | n | CER | CER фразы | CER heldout | UTMOS | ECAPA | пар WAV | DTW ↓ | MCD-like ↓ | F0 r | ударения (слов, unaligned) | RTF | TTFA медиана / p90, с |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for n, s in systems.items():
        st = s["stress"]
        st_s = (
            f"{_fmt(st['accuracy'])} ({st['words']}, {st['unaligned']}/{st['phrases']})"
            if st
            else "—"
        )
        md.append(
            f"| {n} | {s['n']} | {_fmt(s['cer'])} | {_fmt(s['cer_phrases'])} | {_fmt(s['cer_heldout'])} "
            f"| {_fmt(s['utmos'], 2)} | {_fmt(s['ecapa'])} | {s['n_vs_original']} "
            f"| {_fmt(s['dtw'], 1)} | {_fmt(s['mcd_like'], 2)} | {_fmt(s['f0_r'])} "
            f"| {st_s} | {_fmt(s['rtf_mean'])} | {_fmt(s['ttfa_median'])} / {_fmt(s['ttfa_p90'])} |"
        )
    md.append("")
    if ecapa_ref:
        md += [f"ECAPA: косинус к центроиду ({ecapa_ref}).", ""]
    if args.asr:
        md += ["CER — корпусный, обе стороны через asr_normalize.", ""]
    if ref_sys:
        md += [
            f"## Против `{ref_sys}` (те же фразы)",
            "",
            "| система | ECAPA к центроиду | ECAPA к паре | DTW ↓ | MCD-like ↓ | F0 r |",
            "|---|---|---|---|---|---|",
        ]
        for n, s in systems.items():
            self_ = " (сама)" if n == ref_sys else ""
            md.append(
                f"| {n}{self_} | {_fmt(s['ecapa_ref'])} | {_fmt(s['ecapa_pair'])} | {_fmt(s['dtw_ref'], 1)} "
                f"| {_fmt(s['mcd_like_ref'], 2)} | {_fmt(s['f0_r_ref'])} |"
            )
        md.append("")
    for n, s in systems.items():
        bad = [r for r in s["items"] if r.get("cer") and r["cer"] > 0.05]
        if bad:
            md += [f"## {n}: CER > 0.05", ""]
            md += [f"- {r['id']} {r['cer']:.2f}: «{r['text']}» → «{r['transcript']}»" for r in bad]
            md.append("")
        if s["stress"]:
            wrong = [(r["id"], w) for r in s["items"] for w in r["stress"]["words"] if not w["ok"]]
            unal = [r["id"] for r in s["items"] if not r["stress"]["aligned"]]
            md += [f"## {n}: ударения ({s['stress']['data']}), несовпадения", ""]
            md += [
                f"- {i} {w['word']} → `{w['phonemes']}` (эталон {w['ref']}, espeak {w['got']})"
                for i, w in wrong
            ]
            md += [f"- unaligned: {', '.join(unal) or 'нет'}", ""]
    (run / "metrics.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
